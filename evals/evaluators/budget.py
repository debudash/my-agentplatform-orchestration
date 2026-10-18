"""budget: the Run's cost and tokens stayed within the case's limits."""

from evals.case import EvalCase
from evals.evaluators.base import EvalResult, Observed, graded


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    limits = case.limits
    return graded("budget", [
        (f"${observed.cost_usd:.4f} (limit ${limits.max_cost_usd})", observed.cost_usd <= limits.max_cost_usd),
        (f"{observed.tokens} tokens (limit {limits.max_tokens})", observed.tokens <= limits.max_tokens),
    ])
