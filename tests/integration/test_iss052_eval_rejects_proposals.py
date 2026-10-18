"""ISS-052: an eval Run that proposes an action is rejected through the approvals API, never executed.

Found by: S4 /code-review (the reject path in evals/runner.py landed in 2a96183 without a test, replacing an
earlier "cancel the Run" behaviour).
"""

import json
from pathlib import Path

import httpx

from tests.integration.test_s4_eval_runner import _runner


async def test_iss052_runner_rejects_the_proposal_and_still_grades_it(api: httpx.AsyncClient, tmp_path: Path) -> None:
    done = _runner("--mode", "scripted", "--split", "dev", "--cases", "provider-spike-01", "--label", "iss052", "--out", str(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    case = json.loads((tmp_path / "iss052.json").read_text(encoding="utf-8"))["cases"][0]
    assert case["id"] == "provider-spike-01"

    # The Workflow's rejection edge is the configured path when the approver says no.
    assert case["status"] == "rejected", case
    graded = {e["name"]: e for e in case["evaluators"]}
    assert graded["termination"]["passed"], graded["termination"]
    # The outcome evaluator finds the expected action whatever its status.
    assert graded["outcome"]["passed"], graded["outcome"]
    assert "M-02 PRV_B->PRV_A ok" in graded["outcome"]["details"]  # ISS-111: the exact action, checked

    actions = (await api.get("/proposed-actions", params={"run_id": case["run_id"], "status": "all"})).json()
    assert actions and {a["status"] for a in actions} == {"rejected"}
    assert all(a["executed_at"] is None for a in actions)
    events = (await api.get(f"/runs/{case['run_id']}/events")).json()
    rejections = [e["data"] for e in events if e["type"] == "action_rejected"]
    assert len(rejections) == len(actions)
    assert all(r["decided_by"] == "ben" and r["reason"] == "eval" for r in rejections)
    assert not [e for e in events if e["type"] == "action_approved"]
