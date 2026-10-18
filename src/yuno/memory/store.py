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
from yuno.domain.models import AgentSpec, ConversationTurn, MemoryFact, MemoryScope, MemorySections, MemoryStatus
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


def is_expired(expires_at: datetime | None, now: datetime) -> bool:
    return expires_at is not None and expires_at <= now


def is_usable(status: str, expires_at: datetime | None, now: datetime) -> bool:
    """The read-time rule (S8-AC5): only an active fact that hasn't expired may reach a prompt."""
    return status == MemoryStatus.active and not is_expired(expires_at, now)


async def agent_facts(session: AsyncSession, agent_id: uuid.UUID, now: datetime | None = None) -> list[MemoryFact]:
    """Usable facts, oldest first. Pending, rejected and expired facts never leave this function."""
    now = now or engine.now()
    rows = (await session.execute(
        select(Memory).where(Memory.scope == MemoryScope.agent, Memory.agent_id == agent_id,
                             Memory.status == MemoryStatus.active)
        .order_by(Memory.created_at))).scalars().all()
    return [MemoryFact(fact=m.fact, source=m.source, created_at=m.created_at, expires_at=m.expires_at)
            for m in rows if is_usable(m.status, m.expires_at, now)]


def conversation_policy(agent: AgentSpec | None) -> tuple[float, int]:
    """(retention hours, max exchanges): the Agent's own settings, else the platform defaults."""
    settings = get_settings()
    hours = agent.conversation_retention_hours if agent else None
    exchanges = agent.conversation_max_exchanges if agent else None
    return (hours if hours is not None else settings.conversation_retention_hours,
            exchanges if exchanges is not None else settings.conversation_max_exchanges)


async def conversation(session: AsyncSession, chat_key: str, *, before: datetime, agent: AgentSpec | None = None,
                       exclude_run: uuid.UUID | None = None, now: datetime | None = None) -> list[ConversationTurn]:
    """The chat's last N exchanges (2N messages) inside the retention window, oldest first."""
    hours, exchanges = conversation_policy(agent)
    now = now or engine.now()
    since = now - timedelta(hours=hours)
    q = (select(ChannelMessage).where(ChannelMessage.chat_key == chat_key, ChannelMessage.created_at > since,
                                      ChannelMessage.created_at <= before)
         .order_by(desc(ChannelMessage.created_at)).limit(2 * exchanges))
    if exclude_run is not None:  # the message that started this Run is already in its input
        q = q.where(or_(ChannelMessage.run_id.is_(None), ChannelMessage.run_id != exclude_run))
    rows = (await session.execute(q)).scalars().all()
    # ISS-042: both sides are wrapped; the agent's earlier replies may quote what the user sent.
    return [ConversationTurn(speaker="user", text=wrap(chat_key, m.text).text, at=m.created_at) if m.direction == "in"
            else ConversationTurn(speaker="agent", text=wrap(f"{chat_key}:agent", m.text).text, at=m.created_at)
            for m in reversed(rows)]


async def memory_for(session: AsyncSession, agent_id: uuid.UUID | None, run: Run, chat_key: str | None,
                     agent: AgentSpec | None = None) -> MemorySections:
    facts = await agent_facts(session, agent_id) if agent_id else []
    turns = (await conversation(session, chat_key, before=run.created_at, agent=agent, exclude_run=run.id)
             if chat_key else [])
    return MemorySections(facts=facts, conversation=turns)


async def agent_id_for(session: AsyncSession, run: Run, agent_name: str) -> uuid.UUID | None:
    """The Agent behind a name in this Run, from the versions the Run pinned."""
    version_id = run.agent_versions.get(agent_name)
    version = await session.get(AgentVersion, uuid.UUID(version_id)) if version_id else None
    return version.agent_id if version else None


async def prune(now: datetime | None = None) -> int:
    """Retention tick: delete Agent Memory facts past their expires_at. Returns how many went.

    ISS-041: the tick also deleted channel_messages older than the conversation window, but message history
    must stay persisted and visible in the UI. Root cause: Conversation Memory retention was treated as data
    retention. Its retention is now only the read-time window in conversation(); chat history is never
    deleted here, and Run Memory lives as long as its Run (runs.state).
    """
    now = now or engine.now()
    async with session_scope() as s:
        result = await s.execute(delete(Memory).where(Memory.expires_at.is_not(None), Memory.expires_at <= now))
    return result.rowcount


async def retention_tick() -> None:
    await prune()
