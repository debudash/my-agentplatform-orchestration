"""ISS-124: the Evals page of `make run` never shows results. Found by: the user, opening Evals on the dev stack."""

import json
from pathlib import Path

from yuno.seed import committed_eval_reports


def _report(folder: Path, label: str, *, model_result: bool = True) -> None:
    summary = {"mode": "live", "is_model_result": model_result, "banner": "", "split": "test", "cases": 1}
    (folder / f"{label}.json").write_text(json.dumps(
        {"label": label, "mode": "live", "is_model_result": model_result, "banner": "", "summary": summary,
         "cases": [{"id": "noise-01"}]}), encoding="utf-8")


def test_iss124_committed_model_reports_are_loaded_for_the_evals_page(tmp_path: Path) -> None:
    _report(tmp_path, "baseline")
    _report(tmp_path, "scripted-all", model_result=False)
    (tmp_path / "_smoke").mkdir()
    _report(tmp_path / "_smoke", "scripted-dev", model_result=False)
    (tmp_path / "compare.md").write_text("# compare", encoding="utf-8")
    reports = committed_eval_reports(tmp_path)
    assert [(r.label, r.split, r.mode, r.results) for r in reports] == [("baseline", "test", "live", [{"id": "noise-01"}])]


def test_iss124_the_shipped_reports_folder_loads() -> None:
    reports = committed_eval_reports(Path(__file__).parents[2] / "evals" / "reports")
    assert all(r.summary.get("is_model_result") for r in reports)
