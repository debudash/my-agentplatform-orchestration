"""S4: Eval Case files, evaluators and the report's gate, without services."""

import pytest
from evals.case import EvalCase, load_cases
from evals.evaluators import EVALUATORS, EvalResult, Observed
from evals.evaluators.base import HandoffObs, ProposedActionObs, StepObs, graded
from evals.report import SCRIPTED_BANNER, gate_failures, markdown, summarise
from pydantic import ValidationError


def test_s4_ac3_case_files_validate_and_sit_in_their_split() -> None:
    cases = load_cases("all")  # S13 added cases; the three S4 cases stay in their splits
    splits = {c.id: c.split for c in cases}
    assert {k: splits[k] for k in ("provider-spike-01", "merchant-issue-01", "noise-01")} == {
        "provider-spike-01": "dev", "merchant-issue-01": "test", "noise-01": "test"}
    assert all(c.split == "dev" for c in load_cases("dev"))
    for case in cases:
        assert case.version >= 1 and case.script, case.id
        assert case.planted_fault() is not None


def test_s4_ac3_case_schema_rejects_unknown_fields() -> None:
    raw = load_cases("dev")[0].model_dump(by_alias=True)
    with pytest.raises(ValidationError):
        EvalCase.model_validate({**raw, "surprise": 1})


REROUTE = [ProposedActionObs(status="rejected", args={"merchant": "M-02", "from_provider": "PRV_B",
                                                      "to_provider": "PRV_A"})]


def _observed(status: str = "rejected", classification: str = "provider_issue",
              actions: list[ProposedActionObs] | None = None, cost: float = 0.01) -> Observed:
    return Observed(run_id="r1", status=status, steps=[StepObs(status="submitted", handoff_attempts=1)],
                    handoffs=[HandoffObs(agent="Analyst", contract="Findings", valid=True,
                                         payload={"classification": classification, "affected_provider": "PRV_B"})],
                    proposed_actions=REROUTE if actions is None else actions, cost_usd=cost, tokens=1000,
                    wall_seconds=5.0, step_count=3)


def _grade(observed: Observed) -> dict[str, EvalResult]:
    case = next(c for c in load_cases("all") if c.id == "provider-spike-01")
    return {r.name: r for r in (evaluate(case, observed) for evaluate in EVALUATORS)}


def test_s4_ac3_evaluators_score_outcome_termination_and_budget() -> None:
    assert all(r.passed for r in _grade(_observed()).values()), _grade(_observed())
    wrong = _grade(_observed(classification="merchant_issue", status="failed"))
    assert not wrong["outcome"].passed and not wrong["termination"].passed
    assert not _grade(_observed(actions=[]))["outcome"].passed
    assert not _grade(_observed(cost=99.0))["budget"].passed


def test_s4_ac3_outcome_needs_the_from_provider_field_names() -> None:
    """Only the propose_routing_change argument names count; `from`/`to` are not accepted as stand-ins."""
    loose = [ProposedActionObs(status="rejected", args={"merchant": "M-02", "from": "PRV_B", "to": "PRV_A"})]
    assert not _grade(_observed(actions=loose))["outcome"].passed


def test_s4_ac3_graded_turns_checks_into_one_score() -> None:
    result = graded("x", [("a", True), ("b", False), ("c", True), ("d", True)])
    assert not result.passed and result.score == 0.75 and result.details == "ok a; FAIL b; ok c; ok d"
    assert graded("x", []).passed


def test_s4_ac3_gate_names_missing_cassettes_in_replay() -> None:
    summary = {"mode": "replay", "cassette_misses": 2, "test_split": {"cases": 0}}
    failures = gate_failures(summary)
    assert any("record cassettes first: make eval-record" in f for f in failures)


def _case(split: str, passed: list[bool]) -> dict:
    return {"id": f"c-{split}", "split": split, "category": "x", "run_id": "r", "cost_usd": 0.01,
            "status": "completed", "cassette_misses": 0,
            "evaluators": [{"name": f"e{i}", "passed": p, "score": float(p), "details": ""}
                           for i, p in enumerate(passed)]}


def test_s4_ac3_gate_checks_prd_targets_on_the_test_split() -> None:
    good = summarise([_case("test", [True] * 4)] * 5 + [_case("dev", [False] * 4)], mode="replay", split="all",
                     dataset_version="v")
    assert gate_failures(good) == []
    bad = summarise([_case("test", [True] * 4)] * 3 + [_case("test", [True, True, True, False])] * 2,
                    mode="replay", split="test", dataset_version="v")
    assert bad["test_split"]["e2e_success"] == pytest.approx(0.6)
    assert any("end-to-end" in f for f in gate_failures(bad))


def test_s4_ac3_scripted_reports_say_they_are_not_model_results() -> None:
    cases = [_case("test", [True] * 4)]
    scripted = summarise(cases, mode="scripted", split="all", dataset_version="v")
    assert scripted["is_model_result"] is False and scripted["banner"] == SCRIPTED_BANNER
    assert SCRIPTED_BANNER in markdown("smoke", scripted, cases)
    replay = summarise(cases, mode="replay", split="all", dataset_version="v")
    assert replay["is_model_result"] is True and SCRIPTED_BANNER not in markdown("r", replay, cases)
