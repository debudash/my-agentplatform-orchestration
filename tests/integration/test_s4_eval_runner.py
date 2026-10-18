"""S4: the eval runner end to end against the test stack, offline (scripted model, real tools and data).

These prove the harness only. S4-AC3 itself (`make eval` replaying recorded Cassettes) is pending recordings.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
from sqlalchemy import select

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import EvalRun
from yuno.db.session import session_scope

ROOT = Path(__file__).parents[2]
BANNER = "SCRIPTED SMOKE — not model results; scores only prove the harness"


def _runner(*args: str, env: dict[str, str] | None = None, timeout: float = 900) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "evals.runner", *args], cwd=ROOT, capture_output=True,
                          text=True, timeout=timeout, env={**os.environ, **(env or {})})


async def test_s4_ac3_runner_scores_three_cases_and_labels_scripted_reports(api: httpx.AsyncClient,
                                                                            tmp_path: Path) -> None:
    label = unique("s4-ac3")
    marker = await create_agent(api, name=unique("s4-marker"), tools=[])
    await set_script(f"agent:{marker['name']}", [{"tool": "submit_handoff", "input": {"payload": {"result": "x"}}},
                                                {"text": "done"}])
    before = await wait_for_run(api, (await api.post("/runs", json={"agent_id": marker["id"]})).json()["id"])

    done = _runner("--mode", "scripted", "--split", "all", "--cases", "provider-spike-01,merchant-issue-01,noise-01",
                   "--label", label, "--out", str(tmp_path))  # S13 grew the suite; S4's three cases stay
    assert done.returncode == 0, done.stdout + done.stderr
    assert BANNER in done.stdout

    report = json.loads((tmp_path / f"{label}.json").read_text(encoding="utf-8"))
    assert report["mode"] == "scripted" and report["is_model_result"] is False and report["banner"] == BANNER
    summary = report["summary"]
    assert summary["split"] == "all" and summary["cases"] == 3 and len(report["cases"]) == 3
    assert {c["id"] for c in report["cases"]} == {"provider-spike-01", "merchant-issue-01", "noise-01"}
    for field in ("deterministic_pass_rate", "e2e_success", "cost_per_completed_task_usd", "cassette_misses",
                  "dataset_version", "evaluators"):
        assert field in summary, field
    assert summary["cassette_misses"] == 0
    assert summary["deterministic_pass_rate"] == 1.0 and summary["e2e_success"] == 1.0
    for case in report["cases"]:
        names = {e["name"] for e in case["evaluators"]}
        assert {"outcome", "termination", "contract", "budget"} <= names
        for e in case["evaluators"]:
            assert set(e) >= {"name", "passed", "score", "details"}
        want = "rejected" if case["id"] == "provider-spike-01" else "completed"  # evals reject every proposal
        assert case["run_id"] and case["status"] == want, case
    markdown = (tmp_path / f"{label}.md").read_text(encoding="utf-8")
    assert BANNER in markdown and "provider-spike-01" in markdown and "Deterministic pass rate" in markdown

    # Scripted results are never stored as eval results.
    async with session_scope() as s:
        assert (await s.execute(select(EvalRun).where(EvalRun.label == label))).first() is None
    # Each case starts from empty Run tables: the Run made before the eval is gone.
    assert (await api.get(f"/runs/{before['id']}")).status_code == 404


def test_s4_ac3_gate_refuses_scripted_results(tmp_path: Path) -> None:
    done = _runner("--mode", "scripted", "--split", "test", "--out", str(tmp_path), "--gate")
    assert done.returncode == 2
    assert "scripted runs only prove the harness" in done.stderr and "Traceback" not in done.stderr
    assert not list(tmp_path.iterdir()), "nothing runs before the refusal"


def test_s4_ac3_runner_refuses_a_mode_the_gateway_is_not_in(tmp_path: Path) -> None:
    """The test stack's gateway is scripted: asking for replay is a clear error, not a stack trace."""
    done = _runner("--mode", "replay", "--split", "dev", "--out", str(tmp_path))
    assert done.returncode == 2
    assert "gateway is in scripted mode" in done.stderr
    assert "Traceback" not in done.stderr


def test_s4_ac3_runner_refuses_any_database_but_platform_test(tmp_path: Path) -> None:
    """The runner empties Run tables, so it must never point at the demo database."""
    done = _runner("--mode", "scripted", "--split", "dev", "--out", str(tmp_path),
                   env={"DATABASE_URL": "postgresql+asyncpg://yuno:yuno@postgres:5432/platform"})
    assert done.returncode == 2
    assert "only runs against platform_test" in done.stderr and "Traceback" not in done.stderr


async def test_s4_ac3_start_run_limits_only_tighten(api: httpx.AsyncClient) -> None:
    """Eval Cases pass their limits when starting a Run; the lowest of case, Workflow and platform applies."""
    agent = await create_agent(api, name=unique("s4-limits"), tools=[])
    r = await api.post("/runs", json={"agent_id": agent["id"], "limits": {"max_steps": 2, "max_cost_usd": 999.0}})
    assert r.status_code == 201, r.text
    limits = (await api.get(f"/runs/{r.json()['id']}")).json()["limits"]
    assert limits["max_steps"] == 2
    assert limits["max_cost_usd"] < 999.0
    await api.post(f"/runs/{r.json()['id']}/cancel")
