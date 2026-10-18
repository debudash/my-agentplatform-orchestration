"""termination: the Run ended with the expected final status, within the case's Step and time limits."""

from evals.case import EvalCase
from evals.evaluators.base import EvalResult, Observed, graded


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    want, limits = case.expected.final_status, case.limits
    full = f"{observed.status}:{observed.status_reason}" if observed.status_reason else observed.status
    return graded("termination", [
        (f"status {full!r} (want {want!r})", observed.status == want or full.startswith(want)),
        (f"{observed.step_count} Steps (limit {limits.max_steps})", observed.step_count <= limits.max_steps),
        (f"{observed.wall_seconds:.1f}s (limit {limits.max_wall_seconds}s)",
         observed.wall_seconds <= limits.max_wall_seconds),
    ])
