"""S13-AC2: the blind label sheet shows the judge's material without its scores, and its results become live labels."""

import json
from pathlib import Path

import evals.label_sheet as sheet
from evals.judge import load_labels

MATERIAL = {"question": {"question": "PRV_B declines?"}, "tool_results": [], "score_these": {"final_summary": "PRV_B up"},
            "handoffs": [{"agent": "Analyst", "contract": "Findings", "payload": {"summary": "PRV_B up"}}]}
REPORT = {"label": "baseline", "cases": [
    {"id": "provider-spike-01", "category": "provider_spike", "split": "dev", "status": "rejected",
     "judge": {"rubric": "findings-v1", "scores": {"final_summary": 4}, "reasons": {"final_summary": "JUDGE-REASON"},
               "material": MATERIAL}},
    {"id": "provider-spike-02", "category": "provider_spike", "split": "dev", "status": "completed",
     "judge": {"rubric": "findings-v1", "scores": {"final_summary": 2}, "material": MATERIAL}}]}


def test_s13_ac2_label_sheet_is_blind_and_only_lists_labelled_cases() -> None:
    data = sheet.sheet_data(REPORT)
    assert [c["id"] for c in data] == ["provider-spike-01"]  # provider-spike-02 has no label file
    html = sheet.render(data, "baseline")
    assert "JUDGE-REASON" not in html and '"scores"' not in json.dumps(data)
    assert data[0]["items"]["final_summary"]["levels"]["5"]


def test_s13_ac2_pasted_results_become_live_human_labels(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sheet, "LABELS_DIR", tmp_path)
    pasted = ("case: noise-01\nrubric: findings-v1\nlabelled_against: live\nlabeller: human\nscores:\n"
              "  final_summary: 3\n_reasons:\n  final_summary: \"no baseline\"\n")
    [path] = sheet.write_labels(pasted)
    assert path.name == "noise-01.live.yaml" and "# no baseline" in path.read_text(encoding="utf-8")
    monkeypatch.setattr("evals.judge.LABELS_DIR", tmp_path)
    labels = {k: v for k, v in load_labels().items() if v.case == "noise-01" and v.labelled_against == "live"}
    assert labels and next(iter(labels.values())).scores == {"final_summary": 3}
