"""outcome: the expected Proposed Action (or none), plus the classification the Findings should reach, what a chat
reply must mention, and how many Reviewer rejections (feedback loops) the Run should show.

Proposed Actions are matched whatever their status: evals reject every proposal, so a rejected one still
shows the Agents chose the right action.
"""

from typing import Any

from evals.case import EvalCase, ExpectedAction
from evals.evaluators.base import Check, EvalResult, HandoffObs, Observed, ProposedActionObs, graded


def _matches(action: ProposedActionObs, want: ExpectedAction) -> bool:
    args = action.args
    return ((want.merchant is None or args.get("merchant") == want.merchant)
            and args.get("from_provider") == want.from_provider
            and (want.to_provider is None or args.get("to_provider") == want.to_provider))


def _last(handoffs: list[HandoffObs], field: str) -> Any:
    for h in reversed(handoffs):
        if field in h.payload:
            return h.payload[field]
    return None


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    want = case.expected
    checks: list[Check] = []
    if want.classification is not None:
        got = _last(observed.handoffs, "classification")
        checks.append((f"classification {got!r} (want {want.classification!r})", got == want.classification))
    if want.affected_provider is not None:
        got = _last(observed.handoffs, "affected_provider")
        checks.append((f"affected_provider {got!r} (want {want.affected_provider!r})", got == want.affected_provider))
    if want.affected_merchants is not None:
        got = _last(observed.handoffs, "affected_merchants") or []
        checks.append((f"affected_merchants {got} (want {want.affected_merchants})",
                       set(got) == set(want.affected_merchants)))
    if want.reply_mentions is not None:
        reply = str(_last(observed.handoffs, "reply") or "")
        missing = [m for m in want.reply_mentions if m not in reply]
        checks.append((f"reply mentions {want.reply_mentions}" + (f", missing {missing}" if missing else ""),
                       not missing))
    if want.min_review_loops is not None:
        loops = sum(1 for h in observed.handoffs if h.contract == "ReviewVerdict" and h.payload.get("verdict") == "reject")
        checks.append((f"review loops {loops} (want >= {want.min_review_loops})", loops >= want.min_review_loops))
    actions = observed.proposed_actions
    if want.proposed_action == "none":
        checks.append((f"{len(actions)} Proposed Actions (want none)", not actions))
    elif want.proposed_action is not None:
        target = want.proposed_action
        hit = any(_matches(a, target) for a in actions)
        checks.append((f"Proposed Action {target.merchant or '*'} {target.from_provider}->{target.to_provider or '*'} "
                       f"{'found' if hit else 'missing'} among {len(actions)}", hit))
    return graded("outcome", checks)
