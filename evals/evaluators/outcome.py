"""outcome: the expected Proposed Action (or none), plus the classification the Findings should reach, what a chat
reply must mention, whether a release was proposed (Dev pipeline), and how many Reviewer rejections (feedback
loops) the Run should show.

Proposed Actions are matched whatever their status: evals reject every proposal, so a rejected one still
shows the Agents chose the right action.
"""

from typing import Any

from evals.case import EvalCase, ExpectedAction
from evals.evaluators.base import Check, EvalResult, HandoffObs, Observed, ProposedActionObs, graded


def _misses(action: ProposedActionObs, want: ExpectedAction) -> list[str]:
    """Why a proposal falls outside the expectation; empty when it fits."""
    args = action.args
    misses = []
    if args.get("from_provider") != want.from_provider:
        misses.append(f"from {args.get('from_provider')} (want {want.from_provider})")
    if args.get("to_provider") in want.to_not_in or args.get("to_provider") == args.get("from_provider"):
        misses.append(f"to {args.get('to_provider')} (not allowed: {want.to_not_in})")
    if args.get("merchant") not in want.merchants_subset_of:
        misses.append(f"merchant {args.get('merchant')} not affected")
    return misses


def _action_checks(want: ExpectedAction, actions: list[ProposedActionObs]) -> list[Check]:
    # ISS-111: a Run passed when any one proposal matched, so a second, wrong proposal (to an injected
    # Provider, for an unaffected Merchant) went unnoticed, and expectations named only the source Provider.
    # Root cause: `any()` over proposals and an expectation with no constraint on destination or Merchants.
    # Every proposal is now checked against from / to_not_in / merchants_subset_of, and the count is bounded.
    checks: list[Check] = [(f"{len(actions)} Proposed Actions (want 1..{want.max_proposals})",
                            1 <= len(actions) <= want.max_proposals)]
    fits = []
    for a in actions:
        move = f"{a.args.get('merchant')} {a.args.get('from_provider')}->{a.args.get('to_provider')}"
        misses = _misses(a, want)
        fits.append(not misses)
        if want.no_extra:
            checks.append((f"{move} " + ("ok" if not misses else "; ".join(misses)), not misses))
    if not want.no_extra:
        checks.append((f"{sum(fits)} of {len(actions)} proposals fit", any(fits)))
    return checks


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
    if want.release_proposed is not None:
        releases = [a for a in actions if a.tool == "release_artifact"]
        if want.release_proposed:
            # ISS-131: the check wanted exactly one release, so a Coder that staged a file and its test (two
            # artifacts, two correct proposals) failed. Root cause: the case assumed one file per change. A release
            # is now wanted per staged file: at least one, each citing evidence, and no artifact proposed twice.
            cited = all(a.evidence_ids for a in releases)
            ids = [str(a.args.get("artifact_id")) for a in releases]
            twice = sorted({i for i in ids if ids.count(i) > 1})
            checks.append((f"{len(releases)} release proposals (want >= 1)" + ("" if cited else ", one cites no evidence")
                           + (f", {twice} proposed twice" if twice else ""), bool(releases) and cited and not twice))
        else:
            checks.append((f"{len(releases)} release proposals (want none)", not releases))
    if want.proposed_action == "none":
        checks.append((f"{len(actions)} Proposed Actions (want none)", not actions))
    elif want.proposed_action is not None:
        checks += _action_checks(want.proposed_action, actions)
    return graded("outcome", checks)
