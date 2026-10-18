"""S4: Eval Case files, evaluators and the report's gate, without services."""

import pytest
from evals.case import EvalCase, load_cases
from evals.evaluators import EVALUATORS, Observed
from evals.report import gate_failures, summarise
from pydantic import ValidationError


def test_s4_ac3_case_files_validate_and_sit_in_their_split() -> None:
    cases = load_cases("all")
    assert {c.id for c in cases} == {"provider-spike-01", "merchant-issue-01", "noise-01"}
    assert {c.id: c.split for c in cases} == {"provider-spike-01": "dev", "merchant-issue-01": "test",
                                              "noise-01": "test"}
    assert [c.id for c in load_cases("dev")] == ["provider-spike-01"]
    for case in cases:
        assert case.version >= 1 and case.script, case.id
        assert case.planted_fault() is not None


def test_s4_ac3_case_schema_rejects_unknown_fields() -> None:
    raw = load_cases("dev")[0].model_dump(by_alias=True)
    with pytest.raises(ValidationError):
        EvalCase.model_validate({**raw, "surprise": 1})


REROUTE = [{"status": "rejected", "args": {"merchant": "M-02", "from_provider": "PRV_B", "to_provider": "PRV_A"}}]


def _observed(status: str = "rejected", classification: str = "provider_issue",
              actions: list | None = None, cost: float = 0.01) -> Observed:
    return Observed(run_id="r1", status=status, status_reason=None, steps=[{"status": "submitted",
                                                                             "handoff_attempts": 1}],
                    handoffs=[{"agent": "Analyst", "contract": "Findings", "valid": True,
                               "payload": {"classification": classification, "affected_provider": "PRV_B"}}],
                    tool_calls=[], proposed_actions=REROUTE if actions is None else actions, model_calls=[], events=[],
                    cost_usd=cost, tokens=1000, wall_seconds=5.0, step_count=1)


def test_s4_ac3_evaluators_score_outcome_and_termination() -> None:
    case = next(c for c in load_cases("all") if c.id == "provider-spike-01")
    results = {e.name: e(case, _observed()) for e in EVALUATORS}
    assert all(r.passed for r in results.values()), results
    wrong = {e.name: e(case, _observed(classification="merchant_issue", status="failed")) for e in EVALUATORS}
    assert not wrong["outcome"].passed and not wrong["termination"].passed
    assert not {e.name: e(case, _observed(actions=[])) for e in EVALUATORS}["outcome"].passed
    assert not {e.name: e(case, _observed(cost=99.0)) for e in EVALUATORS}["budget"].passed


def test_s4_ac3_gate_names_missing_cassettes_in_replay() -> None:
    summary = {"mode": "replay", "cassette_misses": 2, "test_split": {"cases": 0}}
    failures = gate_failures(summary)
    assert any("record cassettes first: make eval-record" in f for f in failures)


def test_s4_ac3_gate_checks_prd_targets_on_the_test_split() -> None:
    def case(split: str, passed: list[bool]) -> dict:
        return {"split": split, "cost_usd": 0.01, "status": "completed", "cassette_misses": 0,
                "evaluators": [{"name": f"e{i}", "passed": p, "score": float(p), "details": ""}
                               for i, p in enumerate(passed)]}
    good = summarise([case("test", [True] * 4)] * 5 + [case("dev", [False] * 4)], mode="scripted", split="all",
                     dataset_version="v")
    assert gate_failures(good) == []
    bad = summarise([case("test", [True] * 4)] * 3 + [case("test", [True, True, True, False])] * 2,
                    mode="scripted", split="test", dataset_version="v")
    assert bad["test_split"]["e2e_success"] == pytest.approx(0.6)
    assert any("end-to-end" in f for f in gate_failures(bad))
