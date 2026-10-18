"""Proposed Actions and Approvals (S2, S7). Only an approver who did not start the Run may decide."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api import schemas
from yuno.api.app import db
from yuno.api.identity import current_principal, require
from yuno.db.events import emit
from yuno.db.models import AgentVersion, Approval, ProposedAction, Run, Step, ToolCall
from yuno.domain.models import (
    Decision,
    DecisionIn,
    Principal,
    ProposedActionKind,
    ProposedActionStatus,
    Role,
    RunState,
    RunStatus,
)
from yuno.orchestrator import engine

router = APIRouter(prefix="/proposed-actions", tags=["approvals"])


async def _out(session: AsyncSession, a: ProposedAction) -> schemas.ProposedActionOut:
    run = await session.get(Run, a.run_id)
    step = await session.get(Step, a.step_id)
    version = await session.get(AgentVersion, step.agent_version_id) if step else None
    approval = (await session.execute(select(Approval).where(Approval.proposed_action_id == a.id))).scalar_one_or_none()
    calls = {c.evidence_id: c for c in (await session.execute(select(ToolCall).where(
        ToolCall.run_id == a.run_id, ToolCall.ok.is_(True), ToolCall.evidence_id.in_(a.evidence_ids or [])))).scalars()}
    return schemas.ProposedActionOut(
        id=a.id, run_id=a.run_id, step_id=a.step_id, tool=a.tool, kind=a.kind, args=a.args, args_hash=a.args_hash,
        idempotency_key=a.idempotency_key, evidence_ids=list(a.evidence_ids or []),
        evidence=[schemas.EvidenceLink(evidence_id=e, tool=calls[e].tool if e in calls else None,
                                       tool_call_id=calls[e].id if e in calls else None) for e in a.evidence_ids or []],
        status=a.status, result=a.result, execution_attempts=a.execution_attempts, expires_at=a.expires_at,
        created_at=a.created_at, executed_at=a.executed_at, agent=version.spec.get("name") if version else None,
        node_id=step.node_id if step else None, workflow=run.spec.get("name", "?"), run_status=run.status,
        run_triggered_by=run.triggered_by,
        approval=schemas.ApprovalOut.model_validate(approval, from_attributes=True) if approval else None)


@router.get("")
async def list_proposed_actions(status: ProposedActionStatus | Literal["all"] = ProposedActionStatus.pending,
                                run_id: uuid.UUID | None = None, limit: int = Query(100, le=500),
                                session: AsyncSession = Depends(db, scope="function")) -> list[schemas.ProposedActionOut]:
    q = select(ProposedAction).order_by(desc(ProposedAction.created_at)).limit(limit)
    if status != "all":
        q = q.where(ProposedAction.status == status)
    if run_id is not None:
        q = q.where(ProposedAction.run_id == run_id)
    return [await _out(session, a) for a in (await session.execute(q)).scalars().all()]


@router.get("/{action_id}")
async def get_proposed_action(action_id: uuid.UUID,
                              session: AsyncSession = Depends(db, scope="function")) -> schemas.ProposedActionOut:
    action = await session.get(ProposedAction, action_id)
    if action is None:
        raise HTTPException(404, "unknown Proposed Action")
    return await _out(session, action)


@router.post("/{action_id}/decision")
async def decide(action_id: uuid.UUID, body: DecisionIn, session: AsyncSession = Depends(db, scope="function"),
                 principal: Principal = Depends(current_principal)) -> schemas.ApprovalOut:
    require(principal, Role.approver)
    action = await session.get(ProposedAction, action_id, with_for_update=True)
    if action is None:
        raise HTTPException(404, "unknown Proposed Action")
    run = await session.get(Run, action.run_id, with_for_update=True)
    # The starter is trigger.by: the user for manual and fire-now Runs, the creator for scheduled ones, and the
    # chat (never a platform user) for Telegram and simulator Runs, which any approver may decide.
    if run.trigger.get("by", run.triggered_by) == principal.user:
        raise HTTPException(403, f"separation of duties: {principal.user} started this Run and cannot decide on "
                                 "its actions; ask another approver")
    if action.status != ProposedActionStatus.pending:
        raise HTTPException(409, f"this Proposed Action is {action.status}, not pending")
    # ISS-033: an Approval was not bound to what the approver saw, so a decision made on a stale page applied to
    # whatever the action held. The client now sends the hash it displayed, and only a match is recorded.
    if body.args_hash != action.args_hash:
        raise HTTPException(409, "the action's arguments hash differs from the one you reviewed; reload and decide again")
    if action.expires_at <= engine.now():
        raise HTTPException(409, "this Proposed Action has expired")
    # A held tool call (A24) is decided while its Run is running; a side effect once the Run awaits approval.
    tool_call = action.kind == ProposedActionKind.tool_call
    if run.status != (RunStatus.running if tool_call else RunStatus.awaiting_approval):
        raise HTTPException(409, f"the Run is {run.status}, not {'running' if tool_call else 'awaiting approval'}")
    approval = Approval(proposed_action_id=action.id, decision=body.decision.value, decided_by=principal.user,
                        reason=body.reason, args_hash=action.args_hash, created_at=engine.now())
    session.add(approval)
    approved = body.decision == Decision.approve
    action.status = ProposedActionStatus.approved if approved else ProposedActionStatus.rejected
    if not approved and not tool_call:  # the waiting Agent gets a tool call's reason directly
        state = RunState.model_validate(run.state)
        state.approval_feedback.append(body.reason or "rejected without a reason")
        run.state = state.model_dump(mode="json")
    await session.flush()
    await emit(session, run.id, "action_approved" if approved else "action_rejected", {
        "proposed_action_id": str(action.id), "decided_by": principal.user, "reason": body.reason,
        "args_hash": action.args_hash}, step_id=action.step_id)
    return schemas.ApprovalOut.model_validate(approval, from_attributes=True)
