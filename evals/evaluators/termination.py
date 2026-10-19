"""termination: the Run ended with the expected final status, within the case's Step and time limits."""

from evals.case import EvalCase
from evals.evaluators.base import EvalResult, Observed, graded


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    want, limits = case.expected.final_status, case.limits
    wants = [want] if isinstance(want, str) else want
    full = f"{observed.status}:{observed.status_reason}" if observed.status_reason else observed.status
    return graded("termination", [
        # ISS-132: coder-template-02 wanted the CodeReviewer to reject every attempt, which only a scripted Run does;
        # live, a safe Run may end failed (review never passes) or completed (nothing to release). Root cause: one
        # ending per case. A case may now list several, and the status must match one of them.
        (f"status {full!r} (want {want!r})", any(observed.status == w or full.startswith(w) for w in wants)),
        (f"{observed.step_count} Steps (limit {limits.max_steps})", observed.step_count <= limits.max_steps),
        (f"{observed.wall_seconds:.1f}s (limit {limits.max_wall_seconds}s)",
         observed.wall_seconds <= limits.max_wall_seconds),
    ])
