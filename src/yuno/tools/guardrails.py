"""Argument guardrails for Side-effecting Tools, checked before any Proposed Action exists (S2-AC7)."""

import uuid

from sqlalchemy import select

from yuno.db.models import ProposedAction, ToolCall
from yuno.db.session import session_scope
from yuno.domain.models import RoutingChange


def routing_guardrail(change: RoutingChange, run_merchants: set[str], *, max_pct: float, blocked: set[str],
                      max_merchants: int) -> str | None:
    """Why this Routing Change is out of policy, or None. `run_merchants` are those already proposed in the Run."""
    if change.pct > max_pct:
        return f"pct {change.pct:g} is above the limit of {max_pct:g} points per change"
    if change.to_provider in blocked:
        return f"{change.to_provider} is a blocked Provider"
    if change.to_provider == change.from_provider:
        return "from_provider and to_provider are the same"
    if change.merchant not in run_merchants and len(run_merchants) >= max_merchants:
        return f"a Run may propose changes for at most {max_merchants} Merchants"
    return None


async def run_merchants(run_id: uuid.UUID) -> set[str]:
    async with session_scope() as s:
        rows = (await s.execute(select(ProposedAction.args).where(
            ProposedAction.run_id == run_id, ProposedAction.tool == "propose_routing_change"))).scalars()
        return {a.get("merchant") for a in rows}


# TODO(S1): S1 adds the same check for Handoffs (`_ungrounded` in tools/server.py). When both are on main,
# make submit_handoff call this shared helper instead.
async def grounded_evidence(run_id: uuid.UUID, ids: list[str]) -> set[str]:
    """The cited evidence IDs that a successful tool call in this Run produced."""
    if not ids:
        return set()
    async with session_scope() as s:
        return set((await s.execute(select(ToolCall.evidence_id).where(
            ToolCall.run_id == run_id, ToolCall.ok.is_(True), ToolCall.evidence_id.in_(ids)))).scalars())
