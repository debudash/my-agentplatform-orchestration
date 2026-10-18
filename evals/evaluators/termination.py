"""termination: the Run ended with the expected final status, within the case's Step and time limits."""

from typing import Any

from evals.case import EvalCase


def evaluate(case: EvalCase, observed: Any) -> tuple[bool, float, str]:
    want, limits = case.expected.final_status, case.limits
    full = f"{observed.status}:{observed.status_reason}" if observed.status_reason else observed.status
    checks = [
        (f"status {full!r} (want {want!r})", observed.status == want or full.startswith(want)),
        (f"{observed.step_count} Steps (limit {limits.max_steps})", observed.step_count <= limits.max_steps),
        (f"{observed.wall_seconds:.1f}s (limit {limits.max_wall_seconds}s)",
         observed.wall_seconds <= limits.max_wall_seconds),
    ]
    passed = sum(ok for _, ok in checks)
    details = "; ".join(f"{'ok' if ok else 'FAIL'} {text}" for text, ok in checks)
    return passed == len(checks), passed / len(checks), details
