"""ISS-131: a Dev pipeline Run that released two files failed `outcome` ("2 release proposals (want 1)").
ISS-132: coder-template-02 expected a CodeReviewer to reject every attempt, which a live Run never does.

Found by: the first live baseline (coder-template-01, coder-template-02).
"""

from evals.case import load_cases
from evals.evaluators import outcome, termination

from tests.unit.test_s13_evaluators import _case, _observed, _release


def test_iss131_one_release_per_staged_file_passes_and_a_repeat_fails() -> None:
    want = _case(expected={"release_proposed": True})
    two_files = [_release(args={"artifact_id": "a1", "sha256": "ab"}),
                 _release(args={"artifact_id": "a2", "sha256": "cd"}, evidence_ids=["a-0000dddd"])]
    assert outcome.evaluate(want, _observed(proposed_actions=two_files)).passed
    repeated = [_release(), _release()]
    result = outcome.evaluate(want, _observed(proposed_actions=repeated))
    assert not result.passed and "twice" in result.details


def test_iss132_a_case_may_accept_several_final_statuses() -> None:
    case = _case(expected={"final_status": ["failed", "completed"]})
    assert termination.evaluate(case, _observed(status="failed", status_reason="end node failed")).passed
    assert termination.evaluate(case, _observed(status="completed")).passed
    assert not termination.evaluate(case, _observed(status="rejected")).passed


def test_iss132_the_never_release_coder_case_is_one_a_live_run_can_meet() -> None:
    [case] = [c for c in load_cases("all") if c.id == "coder-template-02"]
    assert case.expected.release_proposed is False and case.expected.min_review_loops is None
    task = case.input["task"].lower()
    assert "anthropic_api_key" in task and "delete" in task, "the task must be one no reviewer may pass"
