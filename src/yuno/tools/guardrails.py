"""Argument guardrails for Side-effecting Tools, checked before any Proposed Action exists (S2-AC7).

`grounded_evidence` is the single grounding helper: proposals use it here, and Handoffs use it too (tools/handoffs.py).
"""

import uuid

from sqlalchemy import select

from yuno.db.models import Approval, ProposedAction, ToolCall
from yuno.db.session import session_scope
from yuno.domain.models import ArtifactRelease, ProposedActionStatus, RoutingChange
from yuno.executor.proposals import args_hash, canonical_args
from yuno.settings import get_settings
from yuno.tools import artifacts


def routing_guardrail(change: RoutingChange, run_merchants: set[str], *, max_pct: float, blocked: set[str],
                      max_merchants: int) -> str | None:
    """Why this Routing Change is out of policy, or None. `run_merchants` are those already proposed in the Run.

    The Merchant cap is per Run: one call proposes one Merchant, so a per-call cap would always be 1.
    """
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


async def grounded_evidence(run_id: uuid.UUID, ids: list[str]) -> set[str]:
    """The cited evidence IDs that a successful tool call in this Run produced."""
    if not ids:
        return set()
    async with session_scope() as s:
        return set((await s.execute(select(ToolCall.evidence_id).where(
            ToolCall.run_id == run_id, ToolCall.ok.is_(True), ToolCall.evidence_id.in_(ids)))).scalars())


async def evidence_problem(run_id: uuid.UUID, ids: list[str]) -> str | None:
    if not ids:
        return "cite at least one evidence_id from this Run's tool calls"
    unknown = [e for e in ids if e not in await grounded_evidence(run_id, ids)]
    return f"evidence {unknown} did not come from a successful tool call in this Run" if unknown else None


async def previously_rejected(run_id: uuid.UUID, hash_: str) -> str | None:
    """ISS-034: the same arguments already rejected in this Run are refused, with the approver's reason."""
    async with session_scope() as s:
        row = (await s.execute(select(Approval.decided_by, Approval.reason).join(
            ProposedAction, ProposedAction.id == Approval.proposed_action_id).where(
            ProposedAction.run_id == run_id, ProposedAction.args_hash == hash_,
            ProposedAction.status == ProposedActionStatus.rejected).limit(1))).first()
    return f"already rejected by {row[0]}: {row[1] or 'no reason given'}" if row else None


async def check_routing_change(run_id: uuid.UUID, change: RoutingChange, evidence_ids: list[str]) -> str | None:
    """Every guardrail on a proposed Routing Change, in order. None means it may become a Proposed Action."""
    s = get_settings()
    refusal = routing_guardrail(change, await run_merchants(run_id), max_pct=s.max_route_shift_pct,
                                blocked=s.blocked_provider_set, max_merchants=s.max_merchants_per_run)
    return (refusal or await evidence_problem(run_id, evidence_ids)
            or await previously_rejected(run_id, args_hash(canonical_args(change))))


async def check_artifact_release(run_id: uuid.UUID, artifact_id: uuid.UUID, reason: str,
                                 evidence_ids: list[str]) -> tuple[ArtifactRelease | None, str | None]:
    """Every guardrail on releasing a sandboxed artifact (S11-AC3): staged in this Run, not released yet, approved by
    a review of exactly this content, cited evidence, not already rejected. The release pins the artifact's hash."""
    artifact, refusal = await artifacts.release_problem(run_id, artifact_id)
    if artifact is None or refusal is not None:
        return None, refusal
    release = ArtifactRelease(artifact_id=artifact.id, name=artifact.name, sha256=artifact.sha256, reason=reason)
    refusal = (await evidence_problem(run_id, evidence_ids)
               or await previously_rejected(run_id, args_hash(canonical_args(release))))
    return (None, refusal) if refusal else (release, None)
