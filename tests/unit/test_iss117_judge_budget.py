"""ISS-117: with max_tokens raised to 16000 the gateway would refuse every judge call.
Found by: S13 review-fix work (ISS-115): the judge is attributed to the Run (X-Yuno-Run), and the gateway checks
the Run's cost limit against the call's worst case (16000 Opus output tokens ≈ $0.32, above a $0.25 case limit).
"""

import pytest
from evals import judge
from evals.evaluators.base import HandoffObs, Observed

from yuno.gateway.anthropic_wire import estimate_input_tokens
from yuno.gateway.pricing import worst_case_usd

OBSERVED = Observed(run_id="r", status="completed", cost_usd=0.03,
                    handoffs=[HandoffObs(agent="Analyst", contract="Findings", valid=True,
                                         payload={"summary": "PRV_B is up"})])


def test_iss117_judge_request_fits_the_runs_remaining_budget() -> None:
    items = judge.items_to_score("findings-v1", OBSERVED)
    body = judge.request_body("findings-v1", {"question": "q"}, OBSERVED, items, "claude-opus-5-5",
                              cost_limit_usd=0.25)
    worst = worst_case_usd("claude-opus-5-5", estimate_input_tokens(body), body["max_tokens"])
    assert OBSERVED.cost_usd + worst <= 0.25
    assert judge.MIN_TOKENS <= body["max_tokens"] <= judge.MAX_TOKENS


def test_iss117_too_little_budget_is_a_named_judge_error() -> None:
    items = judge.items_to_score("findings-v1", OBSERVED)
    with pytest.raises(judge.JudgeError, match="cost limit"):
        judge.request_body("findings-v1", {"question": "q"}, OBSERVED, items, "claude-opus-5-5", cost_limit_usd=0.04)
