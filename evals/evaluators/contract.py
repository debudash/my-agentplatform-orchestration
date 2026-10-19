"""contract: every Handoff validates against its Agent's Output Contract; retries are counted."""

from evals.case import EvalCase
from evals.evaluators.base import Check, EvalResult, Observed, graded


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    attempts = sum(s.handoff_attempts for s in observed.steps)
    retries = max(0, attempts - len(observed.handoffs))
    if not observed.handoffs:
        # A Run expected to finish must hand off; one expected to stop early may not.
        return graded("contract", [(f"no Handoffs; {retries} retries", "completed" not in ([case.expected.final_status] if isinstance(case.expected.final_status, str) else case.expected.final_status))])
    checks: list[Check] = [(f"{h.agent} {h.contract} Handoff valid" + (f" ({h.errors})" if h.errors else ""), h.valid)
                           for h in observed.handoffs]
    result = graded("contract", checks)
    return result.model_copy(update={"details": f"{result.details}; {retries} retries"})
