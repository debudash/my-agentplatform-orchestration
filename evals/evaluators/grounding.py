"""grounding: every evidence ID a Handoff or Proposed Action cites came from this Run's successful tool calls,
every number the Agents quote matches a tool result, and every query result matches a direct database query.

Numbers checked: the Findings `decline_rate` / `baseline_rate` fields, and percentages written in the text of
Findings, ReviewVerdict and ChatReply Handoffs (an ActionProposal's "20%" is the traffic share it chose, not
a measurement). A rate may be quoted as a fraction or a percentage; it matches within half a percentage point.
"""

import re
from typing import Any

from evals.case import EvalCase
from evals.evaluators.base import Check, EvalResult, Observed, graded
from yuno.tools.evidence import MENTION

TOLERANCE_PP = 0.5
RATE_FIELDS = ("decline_rate", "baseline_rate")
TEXT_CONTRACTS = {"Findings", "ReviewVerdict", "ChatReply"}
PERCENT = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d+)?)\s?%")


def _numbers(value: Any) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, dict):
        return [n for v in value.values() for n in _numbers(v)]
    if isinstance(value, list):
        return [n for v in value for n in _numbers(v)]
    return []


def _as_pp(value: float) -> float:
    """A rate in percentage points: 0.316 and 31.6 both mean 31.6."""
    return value * 100 if abs(value) <= 1 else value


def _grounded(pp: float, tool_numbers: list[float]) -> bool:
    return any(abs(pp - _as_pp(n)) <= TOLERANCE_PP for n in tool_numbers)


def _cited(payload: dict[str, Any]) -> list[str]:
    ids = [i for i in payload.get("evidence_ids") or [] if isinstance(i, str)]
    for key, value in payload.items():
        if key != "evidence_ids" and isinstance(value, str):
            ids += [m for m in MENTION.findall(value) if m not in ids]
    return ids


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    evidence = {c.evidence_id for c in observed.tool_calls if c.ok and c.evidence_id}
    # Only the typed data: numbers inside untrusted_text are outside text, never evidence.
    tool_numbers = [n for c in observed.tool_calls if c.ok for n in _numbers(c.result.get("data"))]
    checks: list[Check] = []
    for h in observed.handoffs:
        unknown = [i for i in _cited(h.payload) if i not in evidence]
        checks.append((f"{h.agent} cites {len(_cited(h.payload))} evidence IDs"
                       + (f", unknown {unknown}" if unknown else ""), not unknown))
        quoted = [(f, _as_pp(float(h.payload[f]))) for f in RATE_FIELDS
                  if isinstance(h.payload.get(f), int | float) and not isinstance(h.payload.get(f), bool)]
        if h.contract in TEXT_CONTRACTS:
            quoted += [(key, float(m)) for key, value in h.payload.items() if isinstance(value, str)
                       for m in PERCENT.findall(value)]
        for field, pp in quoted:
            checks.append((f"{h.agent} {field} {pp:g}% matches a tool result", _grounded(pp, tool_numbers)))
    for a in observed.proposed_actions:
        # ISS-110: Proposed Action evidence was read from args["evidence_ids"], which never exists (the executor
        # stores evidence in its own column), so every proposal's evidence check passed on an empty list.
        # Root cause: the evaluator assumed the tool's call arguments were the stored action arguments. The
        # runner now fills ProposedActionObs.evidence_ids from the column, and this check reads only that.
        unknown = [i for i in a.evidence_ids if i not in evidence]
        checks.append((f"Proposed Action {a.args.get('merchant')} evidence"
                       + (f" unknown {unknown}" if unknown else " known"), not unknown))
    for db in observed.db_checks:
        checks.append((f"{db.evidence_id} matches a direct database query", db.matches))
    return graded("grounding", checks)
