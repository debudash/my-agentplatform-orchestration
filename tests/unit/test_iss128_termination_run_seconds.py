"""ISS-128: termination measured the Run limit from creation, including queue time and approval waits.

Found by: the first live baseline eval (evals/reports/baseline.json): Runs that sat in the queue or waited for an
approval were failed on wall time, while the platform's own limit (engine.run_seconds) counts from started_at and
excludes approval_wait_seconds.
"""

from datetime import UTC, datetime, timedelta

from evals.evaluators import termination
from evals.runner import run_seconds

from tests.unit.test_s13_evaluators import _case, _observed

T0 = datetime(2026, 10, 18, 12, 0, tzinfo=UTC)


def test_iss128_run_seconds_starts_at_started_at_and_excludes_the_approval_wait() -> None:
    # queued 120 s, ran 200 s of which 80 s waited for a human: the platform counts 120 s
    assert run_seconds(T0 + timedelta(seconds=120), T0 + timedelta(seconds=320), 80.0) == 120.0
    assert run_seconds(None, T0 + timedelta(seconds=320), 0.0) == 0.0  # never started


def test_iss128_queue_time_and_approval_wait_do_not_fail_the_limit() -> None:
    case = _case(limits={"max_wall_seconds": 150}, expected={"final_status": "completed"})
    observed = _observed(wall_seconds=320.0, run_seconds=120.0)
    result = termination.evaluate(case, observed)
    assert result.passed, result.details


def test_iss128_a_run_over_the_limit_it_was_held_to_still_fails() -> None:
    case = _case(limits={"max_wall_seconds": 150}, expected={"final_status": "completed"})
    assert not termination.evaluate(case, _observed(wall_seconds=200.0, run_seconds=160.0)).passed
