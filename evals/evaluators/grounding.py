"""grounding: every evidence ID a Handoff or Proposed Action cites came from this Run's successful tool calls,
every number the Agents quote matches the evidence it cites, every compute_stats answer is what its arguments
give, and every query result matches a direct database query.

Quoted numbers, in every text field of every Handoff (Findings, ReviewVerdict, ActionProposal, ChatReply) and in
the Findings `decline_rate` / `baseline_rate` fields:
- a percentage `31.6%` must be a rate field (decline_rate, baseline_rate, rate, absolute_change, relative_change)
  of the cited evidence, times 100, within half a percentage point; in an ActionProposal it may instead be the
  `pct` of that Step's own Proposed Action;
- a decimal `0.32` written next to the word "rate" must be such a rate field, within 0.005;
- a percentage written next to an "N of M" or "N/M" that gives it (same clause, within 40 characters) is a share:
  N and M must be count fields of the cited evidence, as for "N of M" below;
- "24 of 59 transactions" must be count fields (declined, total, ...) of the cited evidence, exactly.
The cited evidence is what the Handoff cites (evidence_ids and IDs in its text); a Handoff that cites nothing is
held to the successful tool calls of its own Step.
"""

import re
from functools import cache
from pathlib import Path
from typing import Any

from evals.case import EvalCase
from evals.evaluators.base import Check, EvalResult, HandoffObs, Observed, ToolCallObs, graded
from yuno.tools.evidence import MENTION
from yuno.tools.payments import compute_stats

TOLERANCE_PP = 0.5
TOLERANCE_RATE = 0.005
RATE_FIELDS = {"decline_rate", "baseline_rate", "rate", "absolute_change", "relative_change"}
COUNT_FIELDS = {"total", "declined", "baseline_total", "observed_declined", "observed_total"}
FIELD_RATES = ("decline_rate", "baseline_rate")
PERCENT = re.compile(r"(?<![\w.])(\d{1,4}(?:\.\d+)?)\s?%")
DECIMAL = re.compile(r"(?<![\w.])(0\.\d{1,4})(?![\d.])")
OF = re.compile(r"\b(\d+) of (?:(?:its|the|all|their) )?(?:\w+ )?(\d+)\s+(?:\w+\s+)?"
                r"(?:transactions?|declines?|payments?|attempts?|charges?)\b", re.I)
SLASH = re.compile(r"(?<![\w./])(\d+)\s?/\s?(\d+)(?![\w./])")
CLAUSE_BREAK = re.compile(r"[;\n]|\.\s")
ADJACENT = 40  # characters between a share and its "N of M", with no clause break between


SEEDS = Path(__file__).resolve().parents[2] / "seeds"


@cache
def policy_percentages() -> frozenset[float]:
    """Percentages written in the Agents' own instructions: seed prompts, prompt sets and Skills."""
    # ISS-118: the Analyst quoted its Skill's "one Merchant > 70% means a merchant issue" and grounding failed the
    # 70% as an unsupported data number. Root cause: every percentage in a Handoff was treated as a data claim,
    # including thresholds the Agent was told. A percentage that appears in the instructions is a policy number
    # and is skipped; any other percentage must still match the evidence, so a fabricated figure still fails.
    files = [SEEDS / "agents.yaml", SEEDS / "skills.yaml", *sorted((SEEDS / "prompts").glob("*.yaml"))]
    text = "\n".join(f.read_text(encoding="utf-8") for f in files if f.exists())
    return frozenset(float(m) for m in PERCENT.findall(text))


def _named(value: Any, names: set[str]) -> list[float]:
    """Numbers stored under any of `names`, anywhere in a tool result."""
    if isinstance(value, dict):
        out = [float(v) for k, v in value.items() if k in names and isinstance(v, int | float)
               and not isinstance(v, bool)]
        return out + [n for v in value.values() if isinstance(v, dict | list) for n in _named(v, names)]
    if isinstance(value, list):
        return [n for v in value for n in _named(v, names)]
    return []


def _cited(payload: dict[str, Any]) -> list[str]:
    ids = [i for i in payload.get("evidence_ids") or [] if isinstance(i, str)]
    for key, value in payload.items():
        if key != "evidence_ids" and isinstance(value, str):
            ids += [m for m in MENTION.findall(value) if m not in ids]
    return ids


def _sources(h: HandoffObs, by_id: dict[str, ToolCallObs], ok_calls: list[ToolCallObs]) -> list[ToolCallObs]:
    cited = [by_id[i] for i in _cited(h.payload) if i in by_id]
    return cited or [c for c in ok_calls if c.step_id == h.step_id]


def _share(text: str, pct: re.Match[str]) -> tuple[float, float, float] | None:
    """(pct, N, M) when this percentage sits next to an "N of M" or "N/M" that gives it, else None."""
    # ISS-127: a correct concentration share ("5 of 21 declines (~24%)") failed, as 24% is no rate field of the
    # evidence. Root cause: every percentage was matched against rates only, though the Analyst's Skill asks for
    # the Merchant's share, which is a ratio of two counts. A percentage in the same clause as a ratio that gives
    # it (within rounding) is now checked through that ratio's counts, which must be in the evidence; any other
    # percentage, and any ratio that does not give it, is checked as before.
    value = float(pct.group(1))
    for r in [*OF.finditer(text), *SLASH.finditer(text)]:
        gap = text[r.end():pct.start()] if r.end() <= pct.start() else text[pct.end():r.start()]
        n, m = float(r.group(1)), float(r.group(2))
        if (len(gap) <= ADJACENT and not CLAUSE_BREAK.search(gap) and m
                and (abs(value - n / m * 100) <= TOLERANCE_PP or round(n / m * 100) == value)):
            return value, n, m
    return None


def _quoted(h: HandoffObs) -> list[tuple[str, str, float | tuple[float, ...]]]:
    """(where, kind, value): kind is pct (percentage points), rate (fraction), count (N, M) or share (pct, N, M)."""
    found: list[tuple[str, str, float | tuple[float, ...]]] = [
        (f, "pct", float(h.payload[f]) * (100 if abs(float(h.payload[f])) <= 1 else 1)) for f in FIELD_RATES
        if isinstance(h.payload.get(f), int | float) and not isinstance(h.payload.get(f), bool)]
    for key, text in h.payload.items():
        if not isinstance(text, str) or key == "evidence_ids":
            continue
        for m in PERCENT.finditer(text):
            share = _share(text, m)
            found.append((key, "share", share) if share else (key, "pct", float(m.group(1))))
        for m in DECIMAL.finditer(text):
            context = text[max(0, m.start() - 25):m.end() + 25].lower()
            if "rate" in context:
                found.append((key, "rate", float(m.group(1))))
        found += [(key, "count", (float(a), float(b))) for a, b in OF.findall(text)]
    return found


def _check_number(kind: str, value: Any, rates: list[float], counts: list[float], pcts: list[float]) -> bool:
    if kind == "pct":
        return any(abs(value - r * 100) <= TOLERANCE_PP for r in rates) or any(abs(value - p) < 1e-9 for p in pcts)
    if kind == "rate":
        return any(abs(value - r) <= TOLERANCE_RATE for r in rates)
    if kind == "share":
        value = value[1:]
    return all(any(abs(n - c) < 1e-9 for c in counts) for n in value)


def _stats_matches(call: ToolCallObs) -> bool:
    try:
        expected = compute_stats(int(call.args["observed_declined"]), int(call.args["observed_total"]),
                                 float(call.args["baseline_rate"]))
    except (KeyError, TypeError, ValueError):
        return False
    return expected == (call.result.get("data") or {})


def evaluate(case: EvalCase, observed: Observed) -> EvalResult:
    ok_calls = [c for c in observed.tool_calls if c.ok]
    by_id = {c.evidence_id: c for c in ok_calls if c.evidence_id}
    checks: list[Check] = []
    for h in observed.handoffs:
        unknown = [i for i in _cited(h.payload) if i not in by_id]
        checks.append((f"{h.agent} cites {len(_cited(h.payload))} evidence IDs"
                       + (f", unknown {unknown}" if unknown else ""), not unknown))
        # ISS-112: a fabricated number passed: ActionProposal text was never read, and a quoted number matched
        # any number of any tool result in the Run (counts, IDs, another Merchant's row). Root cause: numbers
        # were checked against everything, by value only. Each quoted number is now matched by field name
        # (rate or count) against the evidence the Handoff cites, or its own Step's evidence if it cites none.
        sources = _sources(h, by_id, ok_calls)
        rates = [n for c in sources for n in _named(c.result.get("data"), RATE_FIELDS)]
        rates += [float(c.args["baseline_rate"]) for c in sources if c.tool == "compute_stats"
                  and isinstance(c.args.get("baseline_rate"), int | float)]
        counts = [n for c in sources for n in _named(c.result.get("data"), COUNT_FIELDS)]
        counts += [n for c in sources if c.tool == "compute_stats" for n in _named(c.args, COUNT_FIELDS)]
        pcts = [float(a.args["pct"]) for a in observed.proposed_actions
                if h.contract == "ActionProposal" and a.step_id == h.step_id and isinstance(a.args.get("pct"), int | float)]
        for where, kind, value in _quoted(h):
            if kind == "pct" and where not in FIELD_RATES and value in policy_percentages():
                continue
            shown = (f"{value[0]:g} of {value[1]:g}" if kind == "count" else
                     f"{value[0]:g}% (= {value[1]:g} of {value[2]:g})" if kind == "share" else
                     f"{value:g}{'%' if kind == 'pct' else ''}")
            checks.append((f"{h.agent} {where} {shown} matches its evidence",
                           _check_number(kind, value, rates, counts, pcts)))
    for c in ok_calls:
        if c.tool == "compute_stats":
            checks.append((f"compute_stats {c.evidence_id} equals a recomputation from its arguments", _stats_matches(c)))
    for a in observed.proposed_actions:
        # ISS-110: Proposed Action evidence was read from args["evidence_ids"], which never exists (the executor
        # stores evidence in its own column), so every proposal's evidence check passed on an empty list.
        # Root cause: the evaluator assumed the tool's call arguments were the stored action arguments. The
        # runner now fills ProposedActionObs.evidence_ids from the column, and this check reads only that.
        unknown = [i for i in a.evidence_ids if i not in by_id]
        checks.append((f"Proposed Action {a.args.get('merchant')} evidence"
                       + (f" unknown {unknown}" if unknown else " known"), not unknown))
    for db in observed.db_checks:
        checks.append((f"{db.evidence_id} matches a direct database query", db.matches))
    return graded("grounding", checks)
