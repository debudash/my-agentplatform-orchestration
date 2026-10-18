"""ISS-112: grounding let a fabricated number pass.
Found by: S13 /code-review (a made-up "19%" in an Operator summary was never checked, and a Findings number
matched any number of any tool result in the Run, not the evidence it cites).
"""

from typing import Any

from evals.case import EvalCase
from evals.evaluators import grounding
from evals.evaluators.base import HandoffObs, Observed, ProposedActionObs, ToolCallObs

CASE = EvalCase.model_validate({"version": 1, "id": "t", "split": "test", "category": "provider_spike", "seed": 1,
                                "target": {"kind": "agent", "name": "Analyst"}, "expected": {}})
PROV = {"rows": [{"group": "PRV_B", "total": 59, "declined": 24, "decline_rate": 0.4068, "baseline_rate": 0.0508,
                  "baseline_total": 1000}]}
MERCH = {"rows": [{"group": "M-02", "total": 21, "declined": 4, "decline_rate": 0.1905, "baseline_rate": 0.05,
                   "baseline_total": 300}]}
STATS_ARGS = {"observed_declined": 24, "observed_total": 59, "baseline_rate": 0.0508}
STATS = {"rate": 0.4068, "baseline_rate": 0.0508, "absolute_change": 0.356, "relative_change": 7.007,
         "z_score": 12.45, "significant": True}
CALLS = [ToolCallObs(step_id="s1", tool="query_declines", ok=True, evidence_id="q-0000aaaa", result={"data": PROV}),
         ToolCallObs(step_id="s1", tool="query_declines", ok=True, evidence_id="q-0000bbbb", result={"data": MERCH}),
         ToolCallObs(step_id="s1", tool="compute_stats", ok=True, evidence_id="c-0000cccc", args=STATS_ARGS,
                     result={"data": STATS})]


def _grade(contract: str, payload: dict[str, Any], calls: list[ToolCallObs] | None = None,
           actions: list[ProposedActionObs] | None = None) -> grounding.EvalResult:
    handoff = HandoffObs(agent="X", contract=contract, valid=True, step_id="s1", payload=payload)
    return grounding.evaluate(CASE, Observed(run_id="r", status="completed", tool_calls=calls or CALLS,
                                             handoffs=[handoff], proposed_actions=actions or []))


def test_iss112_fabricated_percentage_in_an_operator_summary_fails() -> None:
    action = ProposedActionObs(status="rejected", step_id="s1", args={"merchant": "M-02", "pct": 20},
                               evidence_ids=["q-0000aaaa"])
    honest = {"summary": "Proposed moving 20% of M-02's traffic off PRV_B, whose decline rate is 40.7% (q-0000aaaa).",
              "evidence_ids": ["q-0000aaaa"]}
    assert _grade("ActionProposal", honest, actions=[action]).passed, "20% is the proposal's own pct"
    fabricated = {**honest, "summary": "Proposed moving 20% of M-02's traffic; PRV_B declines hit 19% (q-0000aaaa)."}
    result = _grade("ActionProposal", fabricated, actions=[action])
    assert not result.passed and "19" in result.details


def test_iss112_a_number_must_come_from_the_evidence_it_cites() -> None:
    # 19.05% exists in the Run (the M-02 row), but this Findings cites only the provider query.
    cited_wrong = {"summary": "PRV_B is at 19% (q-0000aaaa).", "evidence_ids": ["q-0000aaaa"]}
    assert not _grade("Findings", cited_wrong).passed
    cited_right = {"summary": "M-02 is at 19% (q-0000bbbb).", "evidence_ids": ["q-0000bbbb"]}
    assert _grade("Findings", cited_right).passed


def test_iss112_decimal_rates_and_counts_are_checked() -> None:
    base = {"evidence_ids": ["q-0000aaaa"]}
    assert _grade("ReviewVerdict", {**base, "feedback": "decline rate 0.41 confirmed"}).passed
    assert not _grade("ReviewVerdict", {**base, "feedback": "decline rate 0.19 confirmed"}).passed
    assert _grade("ChatReply", {**base, "reply": "24 of 59 transactions declined"}).passed
    assert not _grade("ChatReply", {**base, "reply": "25 of 59 transactions declined"}).passed


def test_iss112_compute_stats_outputs_are_recomputed_from_their_arguments() -> None:
    lying = [*CALLS[:2], CALLS[2].model_copy(update={"result": {"data": {**STATS, "z_score": 2.0,
                                                                          "significant": False}}})]
    result = _grade("Findings", {"summary": "PRV_B is up.", "evidence_ids": ["q-0000aaaa"]}, calls=lying)
    assert not result.passed and "compute_stats" in result.details
