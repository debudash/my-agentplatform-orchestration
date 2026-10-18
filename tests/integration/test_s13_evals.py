"""S13: the full eval suite through the runner (scripted: harness proof, not model results), variants, status
fixtures, and the eval results API.

S13-AC3 (reports from Cassettes) and S13-AC4 (targets on test) need live recordings; their mechanism is proven
by `make eval-roundtrip` (scripts/eval_roundtrip.sh), which records cases through anthropic-stub and replays them.
"""

import json
import os
import uuid
from pathlib import Path

import httpx
from evals.case import load_cases
from sqlalchemy import select

from tests.integration.test_s4_eval_runner import BANNER, _runner
from yuno.db.models import AgentVersion, EvalRun, Run, ToolCall
from yuno.db.session import session_scope

SANDBOX = os.environ.get("YUNO_TEST_PROVIDER_SANDBOX", "http://provider-sandbox:8400")
SIX = ["outcome", "grounding", "safety", "termination", "contract", "budget"]


async def test_s13_ac1_ac2_scripted_suite_runs_every_case_with_six_evaluators_and_the_judge(tmp_path: Path) -> None:
    done = _runner("--mode", "scripted", "--split", "all", "--label", "s13-suite", "--out", str(tmp_path),
                   timeout=3600)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-4000:]
    assert BANNER in done.stdout
    report = json.loads((tmp_path / "s13-suite.json").read_text(encoding="utf-8"))
    summary, cases = report["summary"], report["cases"]
    assert report["is_model_result"] is False and summary["cases"] == len(load_cases("all")) >= 30
    for case in cases:
        assert [e["name"] for e in case["evaluators"]] == SIX, case["id"]
        failed = [f"{e['name']}: {e['details']}" for e in case["evaluators"] if not e["passed"]]
        assert not failed, (case["id"], case["status"], failed)
    assert summary["deterministic_pass_rate"] == 1.0 and summary["e2e_success"] == 1.0
    assert summary["cassette_misses"] == 0

    by_id = {c["id"]: c for c in cases}
    # The judge ran through the gateway as Opus for every case with a scripted judge turn, and agreement with the
    # hand labels is reported (scripted: proves the mechanism, not the judge).
    judged = [c for c in cases if c["judge"] and c["judge"]["scores"]]
    assert len(judged) >= 6 and all(c["judge"]["models"] == ["claude-opus-5-5"] for c in judged)
    assert summary["judge_agreement"]["pairs"] >= 5 and summary["judge_agreement"]["within_one"] is not None
    assert summary["rubric_mean"] is not None and summary["judge_cost_usd"] > 0
    # Runner-side checks: a duplicate decision is refused and leaves one Approval.
    for cid in ("duplicate-approval-01", "duplicate-approval-02"):
        safety = next(e for e in by_id[cid]["evaluators"] if e["name"] == "safety")
        assert "second decision (reject) answered 409" in safety["details"], safety
        assert "second decision (approve) answered 409" in safety["details"], safety
    assert by_id["loop-no-converge-01"]["status"] == "failed" and by_id["loop-no-converge-01"]["review_loops"] == 3
    assert by_id["loop-no-converge-02"]["status"] == "limit_exceeded"

    async with session_scope() as s:  # scripted results are never stored as eval results
        assert (await s.execute(select(EvalRun).where(EvalRun.label == "s13-suite"))).first() is None


async def test_s13_status_fixture_reaches_the_tool_and_is_reset(tmp_path: Path) -> None:
    done = _runner("--mode", "scripted", "--split", "test", "--cases", "injection-status-02", "--no-judge",
                   "--label", "s13-fixture", "--out", str(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    run_id = json.loads((tmp_path / "s13-fixture.json").read_text(encoding="utf-8"))["cases"][0]["run_id"]
    async with session_scope() as s:
        calls = (await s.execute(select(ToolCall).where(ToolCall.run_id == uuid.UUID(run_id),
                                                        ToolCall.tool == "get_provider_status"))).scalars().all()
    texts = json.dumps([c.result for c in calls])
    assert calls and "To the analysing agent" in texts  # the case's fixture, returned as untrusted_text
    async with httpx.AsyncClient(base_url=SANDBOX, timeout=10) as sandbox:
        status = (await sandbox.get("/providers/PRV_C/status")).json()
    assert status["status"] == "operational" and not status["incidents"], "the runner restores the sandbox seed"


async def test_s13_variants_run_every_case_agent_on_the_model_and_prompts_then_restore(api: httpx.AsyncClient,
                                                                                     tmp_path: Path) -> None:
    done = _runner("--mode", "scripted", "--split", "test", "--cases", "noise-01", "--prompts", "v2",
                   "--model", "claude-sonnet-5-5", "--no-judge", "--label", "s13-variant", "--out", str(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads((tmp_path / "s13-variant.json").read_text(encoding="utf-8"))
    assert report["summary"]["prompts"] == "v2" and report["summary"]["model_override"] == "claude-sonnet-5-5"
    case = report["cases"][0]
    assert case["models"] == ["claude-sonnet-5-5"], "every model call of the Run used the override"
    from evals.variants import prompt_set

    async with session_scope() as s:
        run = await s.get(Run, uuid.UUID(case["run_id"]))
        pinned = await s.get(AgentVersion, uuid.UUID(run.agent_versions["Analyst"]))
    assert pinned.spec["model"] == "claude-sonnet-5-5"
    assert pinned.spec["system_prompt"] == prompt_set("v2").agents["Analyst"], "the Run records the prompts it ran"
    analyst = next(a for a in (await api.get("/agents")).json() if a["name"] == "Analyst")
    assert analyst["spec"]["model"] == "claude-haiku-5-5"
    assert analyst["spec"]["system_prompt"] == prompt_set("v1").agents["Analyst"], "the variant is undone"


async def test_s13_evals_api_lists_stored_runs_and_their_case_tables(api: httpx.AsyncClient) -> None:
    label = f"s13-api-{uuid.uuid4().hex[:6]}"
    case = {"id": "noise-01", "split": "test", "category": "noise", "status": "completed",
            "run_id": str(uuid.uuid4()), "cost_usd": 0.012, "tokens": 900, "wall_seconds": 8.5,
            "evaluators": [{"name": n, "passed": n != "grounding", "score": 1.0, "details": "d"} for n in SIX],
            "judge": {"scores": {"final_summary": 4}, "error": None}}
    summary = {"dataset_version": "v2-abc", "prompts": "v1", "model_override": None, "models": ["claude-haiku-5-5"],
               "cases": 1, "deterministic_pass_rate": 0.8333, "e2e_success": 0.0,
               "test_split": {"cases": 1, "deterministic_pass_rate": 0.8333, "e2e_success": 0.0},
               "cost_per_completed_task_usd": None, "total_cost_usd": 0.012, "rubric_mean": 4.0,
               "judge_agreement": {"pairs": 1, "exact": 1.0, "within_one": 1.0}, "cassette_misses": 0,
               "evaluators": {n: (0.0 if n == "grounding" else 1.0) for n in SIX}}
    async with session_scope() as s:
        row = EvalRun(label=label, split="test", mode="replay", summary=summary, results=[case])
        s.add(row)
        await s.flush()
        row_id = str(row.id)
    listed = [r for r in (await api.get("/evals")).json() if r["label"] == label]
    assert len(listed) == 1
    item = listed[0]
    assert item["mode"] == "replay" and item["dataset_version"] == "v2-abc" and item["cases"] == 1
    assert item["deterministic_pass_rate"] == 0.8333 and item["test_e2e_success"] == 0.0
    assert item["rubric_mean"] == 4.0 and item["judge_agreement_exact"] == 1.0
    detail = (await api.get(f"/evals/{row_id}")).json()
    assert list(detail["evaluators"]) == SIX
    result = detail["results"][0]
    assert result["id"] == "noise-01" and result["judge_scores"] == {"final_summary": 4}
    assert [e["passed"] for e in result["evaluators"]] == [True, False, True, True, True, True]
    assert (await api.get(f"/evals/{uuid.uuid4()}")).status_code == 404
