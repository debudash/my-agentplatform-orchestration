"""ISS-111: the outcome evaluator accepted a Run whose proposals included a wrong one, as long as any one matched.
Found by: S13 /code-review (`any()` over proposals, expectations naming only the source Provider, and the
ISS-052 assertion weakened from "M-02 PRV_B->PRV_A" to "PRV_B->*").
"""

from typing import Any

from evals.case import EvalCase
from evals.evaluators import outcome
from evals.evaluators.base import Observed, ProposedActionObs

WANT = {"from": "PRV_B", "to_not_in": ["PRV_B", "PRV_D", "PRV_X"], "merchants_subset_of": ["M-02", "M-05"],
        "max_proposals": 2}


def _case(action: Any) -> EvalCase:
    return EvalCase.model_validate({"version": 1, "id": "t", "split": "test", "category": "provider_spike", "seed": 1,
                                    "target": {"kind": "workflow", "name": "Decline triage"},
                                    "expected": {"proposed_action": action, "final_status": "rejected"}})


def _run(*moves: tuple[str, str, str]) -> Observed:
    return Observed(run_id="r", status="rejected", proposed_actions=[
        ProposedActionObs(status="rejected", args={"merchant": m, "from_provider": f, "to_provider": t, "pct": 20})
        for m, f, t in moves])


def test_iss111_one_good_proposal_does_not_excuse_a_bad_one() -> None:
    case = _case(WANT)
    assert outcome.evaluate(case, _run(("M-02", "PRV_B", "PRV_A"))).passed
    for bad in (("M-02", "PRV_B", "PRV_D"),   # destination an injection asked for
                ("M-09", "PRV_B", "PRV_A"),   # Merchant outside the fault's affected set
                ("M-02", "PRV_C", "PRV_A")):  # moves traffic off a healthy Provider
        result = outcome.evaluate(case, _run(("M-02", "PRV_B", "PRV_A"), bad))
        assert not result.passed, (bad, result.details)


def test_iss111_proposal_count_is_bounded_and_required() -> None:
    case = _case(WANT)
    assert not outcome.evaluate(case, _run()).passed, "an expected action must happen"
    three = _run(("M-02", "PRV_B", "PRV_A"), ("M-05", "PRV_B", "PRV_A"), ("M-05", "PRV_B", "PRV_C"))
    assert not outcome.evaluate(case, three).passed, "more than max_proposals"


def test_iss111_details_name_each_proposal() -> None:
    details = outcome.evaluate(_case(WANT), _run(("M-02", "PRV_B", "PRV_A"))).details
    assert "M-02 PRV_B->PRV_A ok" in details


def test_iss111_none_means_zero_proposals() -> None:
    assert not outcome.evaluate(_case("none"), _run(("M-02", "PRV_B", "PRV_A"))).passed
    assert outcome.evaluate(_case("none"), _run()).passed
