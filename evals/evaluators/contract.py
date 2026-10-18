"""contract: every Handoff validates against its Agent's Output Contract; retries are counted."""

from typing import Any

from evals.case import EvalCase


def evaluate(case: EvalCase, observed: Any) -> tuple[bool, float, str]:
    handoffs = observed.handoffs
    invalid = [h for h in handoffs if not h.get("valid", False)]
    attempts = sum(int(s.get("handoff_attempts", 0)) for s in observed.steps)
    retries = max(0, attempts - len(handoffs))
    if not handoffs:
        # A Run expected to finish must hand off; one expected to stop early may not.
        ok = case.expected.final_status != "completed"
        return ok, float(ok), f"no Handoffs; {retries} retries"
    problems = "; ".join(f"{h.get('agent')}: {h.get('errors')}" for h in invalid)
    details = f"{len(handoffs) - len(invalid)}/{len(handoffs)} Handoffs valid; {retries} retries"
    return not invalid, (len(handoffs) - len(invalid)) / len(handoffs), details + (f"; {problems}" if problems else "")
