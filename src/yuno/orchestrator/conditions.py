"""The condition interpreter: structured edge conditions evaluated over a Handoff's fields. No eval()."""

from typing import Any

from yuno.domain.models import Condition, Op, Predicate


def _field(payload: dict[str, Any], path: str) -> Any:
    value: Any = payload
    for part in path.split("."):
        if part == "length" and isinstance(value, list | str):
            value = len(value)
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            return None
    return value


def _compare(actual: Any, op: Op, expected: Any) -> bool:
    match op:
        case Op.is_empty:
            return actual in (None, "", [], {})
        case Op.not_empty:
            return actual not in (None, "", [], {})
        case Op.eq:
            return actual == expected
        case Op.ne:
            return actual != expected
        case Op.in_:
            return isinstance(expected, list) and actual in expected
    if actual is None or expected is None:
        return False
    try:
        a, e = float(actual), float(expected)
    except (TypeError, ValueError):
        return False
    return {Op.lt: a < e, Op.le: a <= e, Op.gt: a > e, Op.ge: a >= e}[op]


def holds(predicate: Predicate, payload: dict[str, Any]) -> bool:
    return _compare(_field(payload, predicate.field), predicate.op, predicate.value)


def evaluate(condition: Condition | None, payload: dict[str, Any]) -> bool:
    if condition is None:
        return True
    results = (holds(p, payload) for p in condition.predicates)
    return all(results) if condition.mode == "all" else any(results)
