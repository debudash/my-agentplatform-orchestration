"""budget: the Run's cost and tokens stayed within the case's limits."""

from typing import Any

from evals.case import EvalCase


def evaluate(case: EvalCase, observed: Any) -> tuple[bool, float, str]:
    limits = case.limits
    ok_cost = observed.cost_usd <= limits.max_cost_usd
    ok_tokens = observed.tokens <= limits.max_tokens
    score = max(0.0, 1.0 - observed.cost_usd / limits.max_cost_usd) if ok_cost and ok_tokens else 0.0
    details = (f"{'ok' if ok_cost else 'FAIL'} ${observed.cost_usd:.4f} (limit ${limits.max_cost_usd}); "
               f"{'ok' if ok_tokens else 'FAIL'} {observed.tokens} tokens (limit {limits.max_tokens})")
    return ok_cost and ok_tokens, score, details
