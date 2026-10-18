"""S4: the eval runner end to end against the test stack, offline (scripted model, real tools and data)."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]


def _runner(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "evals.runner", *args], cwd=ROOT, capture_output=True,
                          text=True, timeout=900)


def test_s4_ac3_eval_runs_three_cases_offline_and_writes_a_report(tmp_path: Path) -> None:
    done = _runner("--mode", "scripted", "--split", "all", "--label", "s4-ac3", "--out", str(tmp_path), "--gate")
    assert done.returncode == 0, done.stdout + done.stderr

    report = json.loads((tmp_path / "s4-ac3.json").read_text(encoding="utf-8"))
    summary = report["summary"]
    assert summary["mode"] == "scripted" and summary["split"] == "all"
    assert summary["cases"] == 3 and len(report["cases"]) == 3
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

    markdown = (tmp_path / "s4-ac3.md").read_text(encoding="utf-8")
    assert "provider-spike-01" in markdown and "Deterministic pass rate" in markdown


def test_s4_ac3_runner_refuses_a_mode_the_gateway_is_not_in(tmp_path: Path) -> None:
    """The test stack's gateway is scripted: asking for replay is a clear error, not a stack trace."""
    done = _runner("--mode", "replay", "--split", "dev", "--out", str(tmp_path))
    assert done.returncode == 2
    assert "gateway is in scripted mode" in done.stderr
    assert "Traceback" not in done.stderr
