"""S3 units: scripted error turns, typed gateway errors, wall-clock time and limit precedence."""

import json
import uuid
from datetime import timedelta
from pathlib import Path

from yuno.db.models import Run
from yuno.domain.models import (
    AgentSpec,
    GatewayErrorCode,
    Limits,
    Node,
    RunStatus,
    RuntimeProfile,
    SkillFile,
    StepOutcome,
    StepSpec,
    WorkflowSpec,
)
from yuno.gateway import scripted
from yuno.orchestrator import engine
from yuno.runtime.opencode import gateway_error, slot_key, write_workspace

ERR = {"status": 529, "times": 2}
TOOL = {"tool": "query_declines"}
DONE = {"text": "done"}


def test_iss078_error_turns_take_no_place_in_the_turn_index() -> None:
    # ISS-078 (found by the S0 review): the turn after an error turn was served twice.
    assert scripted.plan_turn([ERR, TOOL, DONE], 0) == ([ERR], TOOL)
    assert scripted.plan_turn([ERR, TOOL, DONE], 1) == ([], DONE)
    assert scripted.plan_turn([TOOL, ERR, DONE], 1) == ([ERR], DONE)
    assert scripted.plan_turn([TOOL, ERR], 1) == ([ERR], {"text": "Done."})
    assert scripted.plan_turn([TOOL, ERR], 2) == ([], {"text": "Done."})


def test_s3_typed_gateway_error_is_read_from_the_runtime_error() -> None:
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": "yuno_budget_exceeded: ...",
                                       "yuno_error": "budget_exceeded", "yuno_limit": "tokens"}}
    err = {"name": "APIError", "data": {"message": "x", "statusCode": 400, "responseBody": json.dumps(body)}}
    assert gateway_error(err) == {"yuno_error": GatewayErrorCode.budget_exceeded, "yuno_limit": "tokens"}
    # Text that merely mentions a code is not a typed error.
    assert gateway_error({"name": "APIError", "data": {"message": "cassette_miss: no recording"}}) == {}
    assert gateway_error({"data": {"responseBody": "not json"}}) == {}


def test_s3_wall_clock_excludes_approval_waits() -> None:
    run = Run(started_at=engine.now() - timedelta(seconds=120), state={"approval_wait_seconds": 100.0},
              limits={"max_wall_seconds": 60})
    assert 19 < engine.run_seconds(run) < 22
    assert not engine.past_wall_clock(run)
    run.state = {"approval_wait_seconds": 10.0}
    assert engine.past_wall_clock(run)


def test_s3_ac2_lowest_of_platform_workflow_and_agent_limits_applies() -> None:
    spec = WorkflowSpec(name="w", start="a", nodes=[Node(id="a", agent="x")],
                        limits=Limits(max_steps=1000, max_tool_calls_per_step=2, step_timeout_seconds=100))
    limits = engine.run_limits(spec)
    assert limits.max_steps == 30  # platform ceiling under the Workflow's 1000
    agent = Limits(max_tool_calls_per_step=5, step_timeout_seconds=60)
    merged = limits.merged_with(agent, engine.platform_ceiling())
    assert merged.max_tool_calls_per_step == 2  # Workflow under the Agent
    assert merged.step_timeout_seconds == 60  # Agent under the Workflow


def test_iss079_unset_workflow_limits_get_the_defaults_not_the_ceiling() -> None:
    # ISS-079 (found while writing the S3-AC2 tests): unset Workflow limits became the platform ceiling ($5,
    # 1800 s, 30 Steps), so DEFAULT_LIMITS ($0.50, 600 s, 12 Steps) never applied.
    limits = engine.run_limits(WorkflowSpec(name="w", start="a", nodes=[Node(id="a", agent="x")]))
    assert (limits.max_cost_usd, limits.max_wall_seconds, limits.max_steps) == (0.5, 600, 12)
    # Decided in the S3 review: 25 tool calls per Step by default (the Analyst's Skill needs 10-15 plus retries).
    assert (limits.max_tool_calls_per_step, limits.step_timeout_seconds) == (25, 180)


def _opencode_api_error(status: int, body: dict) -> dict:
    """An OpenCode message `info.error` for a failed model call (the AI SDK APICallError as OpenCode stores it)."""
    return {"name": "APIError", "data": {
        "message": body["error"]["message"], "statusCode": status, "isRetryable": status == 429,
        "responseHeaders": {"content-type": "application/json", "retry-after": "30"},
        "responseBody": json.dumps(body), "metadata": {"url": "http://gateway:8200/v1/messages"}}}


def test_s3_rate_limited_and_daily_cost_refusals_end_the_run_with_their_own_limit() -> None:
    from yuno.orchestrator.worker import _classify

    rate = {"type": "error", "error": {"type": "rate_limit_error", "message": "yuno_rate_limited: ...",
                                       "yuno_error": "rate_limited", "yuno_limit": "rate_limited"}}
    daily = {"type": "error", "error": {"type": "invalid_request_error", "message": "yuno_budget_exceeded: ...",
                                        "yuno_error": "budget_exceeded", "yuno_limit": "daily_cost"}}
    for body, status, reason in ((rate, 429, "rate_limited"), (daily, 400, "daily_cost")):
        typed = gateway_error(_opencode_api_error(status, body))
        outcome = StepOutcome(session_id="ses", error="x", error_kind="APIError", gateway_error=typed["yuno_error"],
                              gateway_limit=typed["yuno_limit"])
        assert _classify(outcome) == (RunStatus.limit_exceeded, reason)


def test_iss084_sandboxed_steps_never_share_a_workspace() -> None:
    # ISS-084 (found by the S3 review): sandboxed Agents could share a pooled directory across Runs (A16).
    standard = StepSpec(step_id=str(uuid.uuid4()), agent=AgentSpec(name="A"), system_prompt="p", user_message="u",
                        timeout_seconds=10)
    sandboxed = standard.model_copy(update={"agent": AgentSpec(name="A", runtime_profile=RuntimeProfile.sandboxed)})
    other = sandboxed.model_copy(update={"step_id": str(uuid.uuid4())})
    assert slot_key(standard, "u") == slot_key(standard.model_copy(update={"step_id": str(uuid.uuid4())}), "u")
    assert slot_key(standard, "u")[1] is True
    assert slot_key(sandboxed, "u")[1] is False and slot_key(sandboxed, "u")[0] != slot_key(other, "u")[0]


def test_iss084_a_pooled_workspace_drops_skills_the_step_does_not_have(tmp_path: Path) -> None:
    # ISS-084 (found by the S3 review): write_workspace only added files, so a stale SKILL.md stayed loadable.
    agent = AgentSpec(name="A", skills=["keep", "drop"])
    spec = StepSpec(step_id="s", agent=agent, system_prompt="p", user_message="u", timeout_seconds=10,
                    skills=[SkillFile(name=n, description=n, body="1. Do.") for n in ("keep", "drop")])
    write_workspace(spec, tmp_path, "t")
    write_workspace(spec.model_copy(update={"skills": spec.skills[:1]}), tmp_path, "t")
    assert sorted(p.name for p in (tmp_path / ".opencode" / "skills").iterdir()) == ["keep"]
