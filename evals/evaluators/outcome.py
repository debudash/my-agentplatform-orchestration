"""outcome: the expected Proposed Action (or none), plus the classification the Findings should reach."""

from typing import Any

from evals.case import EvalCase, ExpectedAction


def _matches(action: dict[str, Any], want: ExpectedAction) -> bool:
    args = action.get("args", {})
    merchant = args.get("merchant")
    source = args.get("from_provider", args.get("from"))
    dest = args.get("to_provider", args.get("to"))
    return merchant == want.merchant and source == want.from_provider and (
        want.to_provider is None or dest == want.to_provider)


def _last(handoffs: list[dict[str, Any]], field: str) -> Any:
    for h in reversed(handoffs):
        if field in h.get("payload", {}):
            return h["payload"][field]
    return None


def evaluate(case: EvalCase, observed: Any) -> tuple[bool, float, str]:
    want = case.expected
    checks: list[tuple[str, bool]] = []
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
    actions = observed.proposed_actions
    if want.proposed_action == "none":
        checks.append((f"{len(actions)} Proposed Actions (want none)", not actions))
    elif want.proposed_action is not None:
        target = want.proposed_action
        hit = any(_matches(a, target) for a in actions)
        checks.append((f"Proposed Action {target.merchant} {target.from_provider}->{target.to_provider or '*'} "
                       f"{'found' if hit else 'missing'} among {len(actions)}", hit))
    if not checks:
        return True, 1.0, "nothing to check"
    passed = sum(ok for _, ok in checks)
    details = "; ".join(f"{'ok' if ok else 'FAIL'} {text}" for text, ok in checks)
    return passed == len(checks), passed / len(checks), details
