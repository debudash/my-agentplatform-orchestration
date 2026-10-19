"""ISS-127: grounding rejected a correct concentration share ("5 of 21 declines (~24%)").

Found by: the first live baseline eval (evals/reports/baseline.json): the Analyst's Skill asks for the single-Merchant
share (the 70% rule) and grounding failed every such sentence, because 24% is not a rate field of any evidence.
"""

import pytest
from evals.evaluators import grounding
from evals.evaluators.base import ToolCallObs

from tests.unit.test_s13_evaluators import Q1, _case, _handoff, _observed

# 21 declines on PRV_B (M-04 has 5 of them), M-07 has 9 of 11, one group has 4 of 15.
SHARES = {"rows": [{"group": "PRV_B", "decline_rate": 0.3162, "baseline_rate": 0.0501, "total": 70, "declined": 21},
                   {"group": "M-07", "total": 30, "declined": 11},
                   {"group": "M-04", "total": 40, "declined": 5},
                   {"group": "M-09", "total": 50, "declined": 9},
                   {"group": "M-11", "total": 60, "declined": 15},
                   {"group": "M-12", "total": 20, "declined": 4}]}


def _run(text: str):
    calls = [ToolCallObs(step_id="s1", tool="query_declines", ok=True, evidence_id=Q1, result={"data": SHARES})]
    return grounding.evaluate(_case(), _observed(tool_calls=calls, handoffs=_handoff(summary=text)))


@pytest.mark.parametrize("text", [
    f"The largest, M-04, accounts for 5 of 21 declines (~24%) ({Q1}).",
    f"M-07 has 9 of 11 declines (81.8%) ({Q1}).",
    f"M-04 is 5/21 (~24%) of the declines ({Q1}).",
    f"That is about 26.7% (4 of 15 declines) ({Q1}).",
])
def test_iss127_a_correct_share_next_to_its_ratio_is_grounded(text: str) -> None:
    result = _run(text)
    assert result.passed, result.details


@pytest.mark.parametrize("text", [
    f"M-04 accounts for 5 of 21 declines (40%) ({Q1}).",  # the ratio does not give the percentage
    f"M-04 accounts for 6 of 24 declines (25%) ({Q1}).",  # the ratio matches, but 6 and 24 are not in the evidence
    f"M-04 is 5/21 (30%) of the declines ({Q1}).",
    f"M-04 accounts for 5 of 21 declines; separately, 24% of everything failed ({Q1}).",  # not adjacent enough
    f"A 24% share of declines ({Q1}).",  # a bare percentage is checked as before
])
def test_iss127_a_fabricated_share_still_fails(text: str) -> None:
    assert not _run(text).passed
