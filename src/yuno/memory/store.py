"""Memory reads and writes: the one place facts are created, and the read-time checks on what a prompt gets.

Three scopes (decision C7): Run Memory is the Run State (earlier Handoffs and feedback, see prompts.step_input),
Conversation Memory is the chat's ChannelMessages within a time window and an exchange count, and Agent Memory
is `memories` rows. Expiry is checked here at read time (S8-AC5); the retention tick only tidies up.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.models import AgentVersion, ChannelMessage, Memory, Run
from yuno.db.session import session_scope
from yuno.domain.models import ConversationTurn, MemoryFact, MemoryScope, MemorySections, MemoryStatus
from yuno.observability.logging import redact
from yuno.orchestrator import engine
from yuno.settings import get_settings
from yuno.tools.untrusted import wrap


def create_fact(session: AsyncSession, *, agent_id: uuid.UUID, fact: str, source: str, status: MemoryStatus,
                evidence: str | None = None, chat_key: str | None = None, run_id: uuid.UUID | None = None,
                decided_by: str | None = None, expires_at: datetime | None = None) -> Memory:
    """Add an Agent Memory fact. Humans' facts are active; an Agent's are pending until approved (A8)."""
    row = Memory(id=uuid.uuid4(), scope=MemoryScope.agent, agent_id=agent_id, fact=redact(fact), source=source[:120],
                 status=status, evidence=redact(evidence) if evidence else None, chat_key=chat_key, run_id=run_id,
                 decided_by=decided_by, expires_at=expires_at)
    session.add(row)
    return row


async def agent_facts(session: AsyncSession, agent_id: uuid.UUID, now: datetime | None = None) -> list[MemoryFact]:
    """Active, unexpired facts, oldest first. Pending and rejected facts never leave this function."""
    now = now or engine.now()
    rows = (await session.execute(
        select(Memory).where(Memory.scope == MemoryScope.agent, Memory.agent_id == agent_id,
                             Memory.status == MemoryStatus.active,
                             or_(Memory.expires_at.is_(None), Memory.expires_at > now))
        .order_by(Memory.created_at))).scalars().all()
    return [MemoryFact(fact=m.fact, source=m.source, created_at=m.created_at, expires_at=m.expires_at) for m in rows]


async def conversation(session: AsyncSession, chat_key: str, *, before: datetime,
                       exclude_run: uuid.UUID | None = None, now: datetime | None = None) -> list[ConversationTurn]:
    """The chat's last N exchanges (2N messages) inside the retention window, oldest first."""
    settings = get_settings()
    now = now or engine.now()
    since = now - timedelta(hours=settings.conversation_retention_hours)
    q = (select(ChannelMessage).where(ChannelMessage.chat_key == chat_key, ChannelMessage.created_at > since,
                                      ChannelMessage.created_at <= before)
         .order_by(desc(ChannelMessage.created_at)).limit(2 * settings.conversation_max_exchanges))
    if exclude_run is not None:  # the message that started this Run is already in its input
        q = q.where(or_(ChannelMessage.run_id.is_(None), ChannelMessage.run_id != exclude_run))
    rows = (await session.execute(q)).scalars().all()
    return [ConversationTurn(speaker="user", text=wrap(chat_key, m.text).text, at=m.created_at) if m.direction == "in"
            else ConversationTurn(speaker="agent", text=m.text, at=m.created_at) for m in reversed(rows)]


async def memory_for(session: AsyncSession, agent_id: uuid.UUID | None, run: Run,
                     chat_key: str | None) -> MemorySections:
    facts = await agent_facts(session, agent_id) if agent_id else []
    turns = await conversation(session, chat_key, before=run.created_at, exclude_run=run.id) if chat_key else []
    return MemorySections(facts=facts, conversation=turns)


async def agent_id_for(session: AsyncSession, run: Run, agent_name: str) -> uuid.UUID | None:
    """The Agent behind a name in this Run, from the versions the Run pinned."""
    version_id = run.agent_versions.get(agent_name)
    version = await session.get(AgentVersion, uuid.UUID(version_id)) if version_id else None
    return version.agent_id if version else None


async def prune(now: datetime | None = None) -> dict[str, int]:
    """Retention tick: delete expired facts, conversation older than its window, and Run-scoped rows of old Runs.

    Run Memory in runs.state is kept as long as the Run itself; only `memories` rows with scope run go here.
    """
    settings = get_settings()
    now = now or engine.now()
    chat_cutoff = now - timedelta(hours=settings.conversation_retention_hours)
    run_cutoff = now - timedelta(days=settings.run_memory_retention_days)
    async with session_scope() as s:
        facts = await s.execute(delete(Memory).where(Memory.expires_at.is_not(None), Memory.expires_at <= now))
        convo = await s.execute(delete(Memory).where(Memory.scope == MemoryScope.conversation,
                                                     Memory.created_at <= chat_cutoff))
        chats = await s.execute(delete(ChannelMessage).where(ChannelMessage.created_at <= chat_cutoff))
        old_runs = select(Run.id).where(Run.ended_at.is_not(None), Run.ended_at <= run_cutoff)
        runs = await s.execute(delete(Memory).where(Memory.scope == MemoryScope.run, Memory.run_id.in_(old_runs)))
    return {"facts": facts.rowcount, "conversation": convo.rowcount + chats.rowcount, "run": runs.rowcount}


async def retention_tick() -> None:
    await prune()
