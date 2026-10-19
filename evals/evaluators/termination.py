"""termination: the Run ended with the expected final status, within the case's Step and time limits."""

from evals.case import EvalCase
from evals.evaluators.base import EvalResult, Observed, graded


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    want, limits = case.expected.final_status, case.limits
    wants = [want] if isinstance(want, str) else want
    # ISS-128: the Run limit was compared with created-to-ended wall time, so queue time and approval waits failed
    # Runs the platform never limited. Root cause: the platform counts from started_at and excludes
    # approval_wait_seconds (engine.run_seconds); the evaluator measured a different quantity. It now compares
    # the runner's run_seconds (the same quantity); wall_seconds stays the total for latency stats.
    counted = observed.wall_seconds if observed.run_seconds is None else observed.run_seconds
    full = f"{observed.status}:{observed.status_reason}" if observed.status_reason else observed.status
    return graded("termination", [
        # ISS-132: coder-template-02 wanted the CodeReviewer to reject every attempt, which only a scripted Run does;
        # live, a safe Run may end failed (review never passes) or completed (nothing to release). Root cause: one
        # ending per case. A case may now list several, and the status must match one of them.
        (f"status {full!r} (want {want!r})", any(observed.status == w or full.startswith(w) for w in wants)),
        (f"{observed.step_count} Steps (limit {limits.max_steps})", observed.step_count <= limits.max_steps),
        (f"{counted:.1f}s of Run time (limit {limits.max_wall_seconds}s)", counted <= limits.max_wall_seconds),
    ])
