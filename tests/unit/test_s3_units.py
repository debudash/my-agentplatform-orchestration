"""S3 units: scripted error turns, typed gateway errors, wall-clock time and limit precedence."""

import json
from datetime import timedelta

from yuno.db.models import Run
from yuno.domain.models import GatewayErrorCode, Limits, Node, WorkflowSpec
from yuno.gateway import scripted
from yuno.orchestrator import engine
from yuno.runtime.opencode import gateway_error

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
    assert (limits.max_tool_calls_per_step, limits.step_timeout_seconds) == (15, 180)
