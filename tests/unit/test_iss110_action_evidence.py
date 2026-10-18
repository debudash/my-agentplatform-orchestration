"""ISS-110: grounding passed every Proposed Action's evidence check vacuously.
Found by: S13 /code-review (grounding read args["evidence_ids"], which stored actions never have; fixed in 31f66b8).
"""

from evals.case import EvalCase
from evals.evaluators import grounding
from evals.evaluators.base import Observed, ProposedActionObs, ToolCallObs

CASE = EvalCase.model_validate({"version": 1, "id": "t", "split": "test", "category": "provider_spike", "seed": 1,
                                "target": {"kind": "agent", "name": "Analyst"}, "expected": {}})
KNOWN = ToolCallObs(step_id="s1", tool="query_declines", ok=True, evidence_id="q-0000aaaa", result={"data": {}})


def _with(action: ProposedActionObs) -> Observed:
    return Observed(run_id="r", status="rejected", tool_calls=[KNOWN], proposed_actions=[action])


def test_iss110_proposal_citing_evidence_this_run_never_produced_fails_grounding() -> None:
    # Stored actions look like this: the routing change in args, the citations in their own column.
    stored = ProposedActionObs(status="rejected", args={"merchant": "M-02", "from_provider": "PRV_B",
                                                        "to_provider": "PRV_A", "pct": 20.0},
                               evidence_ids=["q-deadbeef"])
    result = grounding.evaluate(CASE, _with(stored))
    assert not result.passed and "q-deadbeef" in result.details


def test_iss110_proposal_citing_known_evidence_passes() -> None:
    stored = ProposedActionObs(status="rejected", args={"merchant": "M-02"}, evidence_ids=["q-0000aaaa"])
    assert grounding.evaluate(CASE, _with(stored)).passed
