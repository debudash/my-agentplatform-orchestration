"""ISS-116: compare.md would put reports side by side that were not measured on the same thing.
Found by: S13 /code-review (no check of dataset version, case set, split or limits; model columns mixed dev and
test; Sonnet fallback calls inside a Haiku run were counted as Haiku; no disclosure of who wrote the prompts).
"""

import json
from pathlib import Path
from typing import Any

from evals import compare


def _case(cid: str, split: str, passed: bool = True, cost: float = 0.02, fallback: float = 0.0,
          limits: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": cid, "split": split, "category": "x", "status": "completed", "run_id": "r", "cost_usd": cost,
            "tokens": 10, "cassette_keys": [], "limits": limits or {"max_steps": 4, "max_cost_usd": 0.25},
            "fallback_calls": 1 if fallback else 0, "fallback_cost_usd": fallback,
            "evaluators": [{"name": "outcome", "passed": passed, "score": float(passed), "details": ""}]}


def _write(folder: Path, label: str, cases: list[dict[str, Any]], dataset: str = "v2-aaa", split: str = "all",
           models: list[str] | None = None, prompts: str = "v1", override: str | None = None) -> None:
    summary = {"mode": "live", "split": split, "dataset_version": dataset, "prompts": prompts,
               "model_override": override, "models": models or ["claude-haiku-5-5"], "cases": len(cases),
               "rubric_mean": None, "total_cost_usd": sum(c["cost_usd"] for c in cases),
               "cost_per_completed_task_usd": None, "completed_tasks": 0,
               "test_split": {"cases": 0, "deterministic_pass_rate": 0, "e2e_success": 0}}
    (folder / f"{label}.json").write_text(json.dumps({"is_model_result": True, "summary": summary, "cases": cases}))


def _md(folder: Path) -> str:
    assert compare.main(["--reports", str(folder)]) == 0
    return (folder / "compare.md").read_text(encoding="utf-8")


def test_iss116_mismatched_reports_are_refused(tmp_path: Path) -> None:
    base = [_case("a", "test"), _case("b", "dev")]
    _write(tmp_path, "baseline", base)
    _write(tmp_path, "final", base, dataset="v2-bbb", prompts="v2")
    assert "refused" in _md(tmp_path) and "dataset_version" in _md(tmp_path)
    _write(tmp_path, "final", [_case("a", "test")], prompts="v2")
    assert "case set" in _md(tmp_path)
    _write(tmp_path, "final", [_case("a", "test", limits={"max_steps": 9}), _case("b", "dev")], prompts="v2")
    assert "limits" in _md(tmp_path)
    _write(tmp_path, "final", base, prompts="v2")
    assert "refused" not in _md(tmp_path)


def test_iss116_model_columns_use_the_test_split_and_show_fallbacks(tmp_path: Path) -> None:
    _write(tmp_path, "baseline", [_case("a", "test", cost=0.02, fallback=0.01), _case("b", "dev", cost=5.0)])
    _write(tmp_path, "sonnet", [_case("a", "test", cost=0.4), _case("b", "dev", cost=5.0)],
           models=["claude-sonnet-5-5"], override="claude-sonnet-5-5")
    text = _md(tmp_path)
    assert "$0.0200" in text and "$0.4000" in text, "cost per completed task on test only (dev costs left out)"
    assert "$5.0" not in text.split("## Model comparison")[1].split("## Judge")[0]
    assert "1 / $0.0100" in text, "fallback calls and their cost shown apart"


def test_iss116_compare_discloses_who_wrote_the_prompts(tmp_path: Path) -> None:
    assert "written by the same AI that authored the test cases" in _md(tmp_path)
