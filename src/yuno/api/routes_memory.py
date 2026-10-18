"""Memory editor: list, add, edit and delete Agent Memory facts, and approve or reject Pending Memories."""

import hashlib
import hmac
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api.app import db
from yuno.api.identity import current_principal, require
from yuno.db.events import emit
from yuno.db.models import Agent, Memory, Run
from yuno.domain.models import (
    Decision,
    MemoryDecisionIn,
    MemoryIn,
    MemoryOut,
    MemoryScope,
    MemoryStatus,
    MemoryUpdate,
    Principal,
    Role,
)
from yuno.memory import store
from yuno.observability.logging import redact
from yuno.orchestrator import engine
from yuno.tools.untrusted import wrap

router = APIRouter(prefix="/memories", tags=["memory"])


def _out(m: Memory, agent: str | None) -> MemoryOut:
    suspected = wrap("memory", f"{m.fact}\n{m.evidence or ''}").injection_suspected
    expired = m.status == MemoryStatus.active and store.is_expired(m.expires_at, engine.now())
    return MemoryOut(id=m.id, scope=MemoryScope(m.scope), agent_id=m.agent_id, agent=agent, run_id=m.run_id,
                     chat_key=m.chat_key, fact=m.fact, source=m.source, evidence=m.evidence,
                     status=MemoryStatus(m.status), decided_by=m.decided_by, expires_at=m.expires_at,
                     created_at=m.created_at, injection_suspected=suspected, expired=expired)


async def _agent_name(session: AsyncSession, agent_id: uuid.UUID | None) -> str | None:
    agent = await session.get(Agent, agent_id) if agent_id else None
    return agent.name if agent else None


async def _get(session: AsyncSession, memory_id: uuid.UUID) -> Memory:
    row = await session.get(Memory, memory_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "unknown Memory")
    return row


@router.get("")
async def list_memories(agent_id: uuid.UUID | None = None, status: MemoryStatus | None = None,
                        scope: MemoryScope | None = None,
                        session: AsyncSession = Depends(db, scope="function")) -> list[MemoryOut]:
    q = select(Memory, Agent.name).outerjoin(Agent, Agent.id == Memory.agent_id).order_by(desc(Memory.created_at))
    if agent_id:
        q = q.where(Memory.agent_id == agent_id)
    if status:
        q = q.where(Memory.status == status)
    if scope:
        q = q.where(Memory.scope == scope)
    return [_out(m, name) for m, name in (await session.execute(q.limit(500))).all()]


@router.post("", status_code=201)
async def add_memory(body: MemoryIn, session: AsyncSession = Depends(db, scope="function"),
                     principal: Principal = Depends(current_principal)) -> MemoryOut:
    """A human's fact is active at once (decision A8)."""
    require(principal, Role.operator)
    name = await _agent_name(session, body.agent_id)
    if name is None:
        raise HTTPException(422, "unknown Agent")
    row = store.create_fact(session, agent_id=body.agent_id, fact=body.fact, source=f"human:ui:{principal.user}",
                            status=MemoryStatus.active, decided_by=principal.user, expires_at=body.expires_at)
    await session.flush()
    await session.refresh(row)
    return _out(row, name)


@router.put("/{memory_id}")
async def edit_memory(memory_id: uuid.UUID, body: MemoryUpdate, session: AsyncSession = Depends(db, scope="function"),
                      principal: Principal = Depends(current_principal)) -> MemoryOut:
    """Edit an active fact. The edit makes it the editor's fact.

    ISS-040: PUT rewrote any fact, including a pending or approved agent proposal, while it kept its
    `agent:` source and the approver's decided_by, so a fact could say something nobody approved. Root
    cause: edits never changed provenance and approval was not bound to the text. Now a pending (or
    rejected) fact can't be edited, an edit re-attributes the fact to the editor (source human:ui:<user>,
    decided_by cleared, `memory_edited` event), and a decision must carry the hash of the text it approves.
    """
    require(principal, Role.operator)
    row = await _get(session, memory_id)
    if row.status != MemoryStatus.active:
        raise HTTPException(409, f"Memory is {row.status}; only active facts can be edited")
    previous = row.source
    row.fact, row.expires_at = redact(body.fact), body.expires_at
    row.source, row.decided_by = f"human:ui:{principal.user}", None
    await emit(session, row.run_id, "memory_edited", {"memory_id": str(row.id), "by": principal.user,
                                                      "previous_source": previous})
    return _out(row, await _agent_name(session, row.agent_id))


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                        principal: Principal = Depends(current_principal)) -> None:
    require(principal, Role.operator)
    await session.delete(await _get(session, memory_id))


@router.post("/{memory_id}/decision")
async def decide_memory(memory_id: uuid.UUID, body: MemoryDecisionIn,
                        session: AsyncSession = Depends(db, scope="function"),
                        principal: Principal = Depends(current_principal)) -> MemoryOut:
    """Operators approve or reject a Pending Memory (story 69). Only an approved fact ever reaches a prompt.

    Separation of duties (A15): nobody approves a fact proposed by a Run they started.
    """
    require(principal, Role.operator)
    row = await _get(session, memory_id)
    if row.status != MemoryStatus.pending:
        raise HTTPException(409, f"Memory is {row.status}, not pending")
    if not hmac.compare_digest(body.fact_hash, hashlib.sha256(row.fact.encode()).hexdigest()):  # ISS-040
        raise HTTPException(409, "the fact changed since it was shown; reload and review it again")
    run = await session.get(Run, row.run_id) if row.run_id else None
    if body.decision == Decision.approve and run is not None and run.triggered_by == principal.user:
        raise HTTPException(403, f"{principal.user} started Run {run.id} and can't approve a fact it proposed")
    row.status = MemoryStatus.active if body.decision == Decision.approve else MemoryStatus.rejected
    row.decided_by = principal.user
    await emit(session, row.run_id, "memory_decided", {"memory_id": str(row.id), "decision": body.decision.value,
                                                       "by": principal.user, "reason": body.reason})
    return _out(row, await _agent_name(session, row.agent_id))
