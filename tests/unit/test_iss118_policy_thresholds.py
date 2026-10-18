"""ISS-118: a threshold an Agent quotes from its own instructions is not a data claim.

Found by: the first live eval smoke (2026-10-18). The Analyst wrote "one Merchant > 70% would be a merchant issue"
(the 70% comes from its decline-triage-procedure Skill) and grounding failed it as an unsupported number.
"""

from evals.evaluators import grounding

from tests.unit.test_s13_evaluators import Q1, _case, _handoff, _observed


def test_iss118_policy_threshold_from_the_skill_is_not_a_data_claim() -> None:
    quoted = _handoff(summary=f"PRV_B spike ({Q1}); no single Merchant is above 70%, so not a merchant issue")
    assert grounding.evaluate(_case(), _observed(handoffs=quoted)).passed


def test_iss118_a_fabricated_data_number_still_fails() -> None:
    fabricated = _handoff(summary=f"PRV_B declines hit 19% ({Q1})")
    assert not grounding.evaluate(_case(), _observed(handoffs=fabricated)).passed
