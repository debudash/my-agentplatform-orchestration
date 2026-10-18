"""Inbox processor: worker ticks that turn stored inbound messages into Runs, replies and notifications.

Three ticks, so none of them ever waits for a model:
1. process_inbox, start: claim unprocessed rows with no Run yet and store the inbound ChannelMessage.
   Commands are parsed by code: `/remember <fact>` saves an Agent Memory, `/triage <question>` starts the
   decline-triage Workflow. Anything else starts a single-Agent Run of the channel's Agent. The Run's id
   is written onto the row (`run_kind` "reply" for a chat answer, "notify" for a Workflow the chat started).
2. process_inbox, notify: for rows whose Run reached awaiting_approval or a final status the chat hasn't
   heard about, store the outbound message: the ChatReply for "reply" Runs, a status note otherwise.
3. deliver_replies: send stored outbound messages, retrying failures.
A restart resumes every phase from the database (T5).
"""

import uuid
from typing import Any

from sqlalchemy import desc, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.channels.adapters import adapter_for
from yuno.db.events import emit
from yuno.db.models import Agent, AgentVersion, ChannelMessage, InboxUpdate, Memory, Run, Workflow
from yuno.db.session import session_scope
from yuno.domain.models import (
    TERMINAL_RUN_STATUSES,
    AgentSpec,
    InboundMessage,
    MemoryScope,
    MemoryStatus,
    RunState,
    RunStatus,
    Trigger,
)
from yuno.observability.logging import get_logger, log_fields, redact
from yuno.orchestrator import engine
from yuno.settings import get_settings
from yuno.tools.untrusted import wrap

log = get_logger("yuno.channels.processor")
BATCH = 10
MAX_DELIVERY_ATTEMPTS = 5
TRIAGE_TEMPLATE = "decline-triage"
NOTIFY_STATUSES = [RunStatus.awaiting_approval.value, *(s.value for s in TERMINAL_RUN_STATUSES)]
_status_emitted = False


async def channel_agent(session: AsyncSession) -> tuple[Agent, AgentSpec] | None:
    """CHANNEL_AGENT if set, else the most recently saved Agent with "telegram" in its channels."""
    wanted = get_settings().channel_agent
    rows = (await session.execute(
        select(Agent, AgentVersion).join(AgentVersion, AgentVersion.agent_id == Agent.id)
        .where(Agent.deleted.is_(False), AgentVersion.version == Agent.current_version)
        .order_by(desc(AgentVersion.created_at)))).all()
    for agent, version in rows:
        spec = AgentSpec.model_validate(version.spec)
        if (wanted and spec.name == wanted) or (not wanted and "telegram" in spec.channels):
            return agent, spec
    return None


async def _recent(session: AsyncSession, key: str, limit: int) -> list[dict[str, Any]]:
    rows = (await session.execute(select(ChannelMessage).where(ChannelMessage.chat_key == key)
                                  .order_by(desc(ChannelMessage.created_at)).limit(limit))).scalars().all()
    return [{"from": "user", "text": wrap(key, m.text).text} if m.direction == "in" else {"from": "agent", "text": m.text}
            for m in reversed(rows)]


def _say(session: AsyncSession, row: InboxUpdate, text_: str, agent: str | None = None,
         run_id: uuid.UUID | None = None) -> None:
    """Store an outbound message; deliver_replies sends it."""
    session.add(ChannelMessage(channel=row.channel, chat_key=row.chat_key, direction="out", text=redact(text_),
                               agent=agent, run_id=run_id))


def _done(row: InboxUpdate, error: str | None = None) -> None:
    row.processed, row.processed_at, row.error = True, engine.now(), error


def _command(text_: str, name: str) -> str | None:
    """The argument of `/name <arg>`, or None if the message isn't that command."""
    stripped = text_.strip()
    head, _, rest = stripped.partition(" ")
    return rest.strip() if head.lower() == f"/{name}" else None


async def _start_triage(session: AsyncSession, row: InboxUpdate, message: InboundMessage, question: str) -> None:
    """A human typed /triage: start the decline-triage Workflow and tell the chat (decision A17)."""
    if not question:
        _say(session, row, "Usage: /triage <question>")
        return _done(row)
    wf = (await session.execute(select(Workflow).where(Workflow.template == TRIAGE_TEMPLATE,
                                                       Workflow.deleted.is_(False))
                                .order_by(desc(Workflow.created_at)))).scalars().first()
    if wf is None:
        _say(session, row, "The decline-triage Workflow is not installed.")
        return _done(row, "no triage workflow")
    run = await engine.create_run(session, workflow_id=wf.id,
                                  run_input={"question": question, "requested_via": row.chat_key},
                                  trigger=Trigger(kind=message.channel, by=row.chat_key, ref=str(row.id)))
    row.run_id, row.run_kind = run.id, "notify"
    _say(session, row, f"Started triage Run {run.id}. I'll message you here when it needs approval or finishes.",
         run_id=run.id)
    _done(row)


async def _start(session: AsyncSession, row: InboxUpdate) -> None:
    """Phase 1 for one locked row."""
    message = adapter_for(row.channel).parse(row.payload)
    if message is None:
        return _done(row, "unparseable payload")
    found = await channel_agent(session)
    history = await _recent(session, row.chat_key, get_settings().channel_history_messages)
    inbound = ChannelMessage(channel=row.channel, chat_key=row.chat_key, direction="in", text=redact(message.text),
                             agent=found[1].name if found else None)
    session.add(inbound)
    if (question := _command(message.text, "triage")) is not None:
        await _start_triage(session, row, message, question)
        inbound.run_id = row.run_id
        return None
    if found is None:
        _say(session, row, "No Agent is connected to this channel.")
        return _done(row, "no channel agent")
    agent, spec = found
    if (fact := _command(message.text, "remember")) is not None:
        if not fact:
            _say(session, row, "Usage: /remember <fact>", spec.name)
            return _done(row)
        session.add(Memory(scope=MemoryScope.agent, agent_id=agent.id, chat_key=row.chat_key, fact=redact(fact),
                           source=f"human:{row.chat_key}", status=MemoryStatus.active, decided_by=row.chat_key))
        _say(session, row, "Saved.", spec.name)
        return _done(row)
    run = await engine.create_run(
        session, agent_id=agent.id,
        run_input={"channel": row.channel, "chat_key": row.chat_key,
                   "message": wrap(row.chat_key, message.text).model_dump(),
                   "recent_conversation": history},
        trigger=Trigger(kind=message.channel, by=row.chat_key, ref=str(row.id)))
    inbound.run_id = row.run_id = run.id
    row.run_kind = "reply"
    log.info("chat run started", extra=log_fields(chat_key=row.chat_key, run_id=str(run.id)))
    return None


def _chat_reply(run: Run) -> dict[str, Any] | None:
    state = RunState.model_validate(run.state)
    return next((h.payload for h in reversed(state.handoffs) if h.contract == "ChatReply"), None)


async def _notify(session: AsyncSession, row: InboxUpdate, run: Run) -> None:
    """Phase 2: tell the chat about its Run's new status. Approvals are never possible in chat (T3)."""
    agent = next(iter(run.agent_versions), None)
    status = RunStatus(run.status)
    row.notified_status = status.value
    if status == RunStatus.awaiting_approval:
        _say(session, row, f"Run {run.id} is waiting for approval. Approvals happen only in the web UI, "
                           "never in this chat.", agent, run.id)
        return
    if row.run_kind == "reply":
        payload = _chat_reply(run) if status == RunStatus.completed else None
        if payload is None:
            _say(session, row, f"Sorry, I couldn't answer that (Run {status.value}).", agent, run.id)
            return _done(row, f"run {status.value}: {run.status_reason or ''}".strip())
        _say(session, row, str(payload.get("reply", "")), agent, run.id)
        return _done(row)
    reason = f" ({run.status_reason})" if run.status_reason and status != RunStatus.completed else ""
    _say(session, row, f"Run {run.id} finished: {status.value}{reason}.", agent, run.id)
    _done(row)


async def deliver_replies() -> None:
    """Send stored outbound ChannelMessages that haven't been delivered yet.

    ISS-005: a reply whose send failed (or whose worker died before sending) was stored but never
    delivered, and nothing noticed. Outbound messages are now an outbox: a message is claimed with SKIP
    LOCKED and its attempt is recorded and committed before the send, so a crash can't cause a silent loss
    or a tight resend loop. Failures back off (2 s x attempts) and stop after MAX_DELIVERY_ATTEMPTS.
    """
    async with session_scope() as s:
        due = (await s.execute(
            select(ChannelMessage).where(
                ChannelMessage.direction == "out", ChannelMessage.delivered_at.is_(None),
                ChannelMessage.delivery_attempts < MAX_DELIVERY_ATTEMPTS,
                text("(last_attempt_at IS NULL OR last_attempt_at < now() - make_interval(secs => 2 * delivery_attempts))"))
            .order_by(ChannelMessage.created_at).limit(BATCH).with_for_update(skip_locked=True))).scalars().all()
        for m in due:
            m.delivery_attempts += 1
            m.last_attempt_at = engine.now()
        claimed = [(m.id, m.channel, m.chat_key, m.text) for m in due]
    for message_id, channel, key, body in claimed:
        error = None
        try:
            await adapter_for(channel).send(key, body)
        except Exception as exc:  # noqa: BLE001 - recorded on the message and retried by a later tick
            error = redact(str(exc))[:500]
            log.warning("reply not delivered", extra=log_fields(chat_key=key, error=error))
        async with session_scope() as s:
            values = {"delivery_error": error} if error else {"delivered_at": engine.now(), "delivery_error": None}
            await s.execute(update(ChannelMessage).where(ChannelMessage.id == message_id).values(**values))


async def _emit_status_once() -> None:
    global _status_emitted
    if _status_emitted:
        return
    telegram = adapter_for("telegram")
    async with session_scope() as s:
        await emit(s, None, "channel_status", {"telegram_configured": telegram.configured,
                                               "allowlist_size": telegram.allowlist_size})
    _status_emitted = True


async def prune_rate_counters() -> None:
    async with session_scope() as s:
        await s.execute(text("DELETE FROM rate_counters WHERE window_start < now() - interval '1 day'"))


async def start_rows(session: AsyncSession, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    """Phase 1 for candidate rows. Returns the ids this call claimed; the caller commits.

    ISS-004: two workers could both start a Run for one update. The claim locked the row but never wrote
    to it, so a worker whose read predated the other's commit saw no Run and started a second one. Now
    each row is re-read under its lock (a fresh statement sees the committed run_id) and its run_id is
    written in the same transaction; the unique index on run_id backs it up.
    """
    claimed: list[uuid.UUID] = []
    for row_id in ids:
        row = (await session.execute(
            select(InboxUpdate).where(InboxUpdate.id == row_id, InboxUpdate.processed.is_(False),
                                      InboxUpdate.run_id.is_(None))
            .with_for_update(skip_locked=True).execution_options(populate_existing=True))).scalar_one_or_none()
        if row is None:
            continue
        try:
            async with session.begin_nested():
                await _start(session, row)
        except Exception as exc:  # noqa: BLE001 - a bad row is parked with its error, not retried forever
            log.exception("inbox row failed", extra=log_fields(inbox_id=str(row_id)))
            await session.execute(update(InboxUpdate).where(InboxUpdate.id == row_id).values(
                processed=True, processed_at=engine.now(), error=redact(str(exc))[:500]))
            continue
        claimed.append(row_id)
    return claimed


async def process_inbox() -> None:
    await _emit_status_once()
    async with session_scope() as s:
        ids = (await s.execute(text("""
            SELECT id FROM inbox_updates WHERE NOT processed AND run_id IS NULL
            ORDER BY created_at LIMIT :n"""), {"n": BATCH})).scalars().all()
        await start_rows(s, list(ids))
    async with session_scope() as s:
        pairs = (await s.execute(text("""
            SELECT i.id, r.id FROM inbox_updates i JOIN runs r ON r.id = i.run_id
            WHERE r.status = ANY(:watch) AND i.notified_status IS DISTINCT FROM r.status
              AND (i.notified_status IS NULL OR NOT i.notified_status = ANY(:terminal))
            ORDER BY i.created_at FOR UPDATE OF i SKIP LOCKED LIMIT :n"""),
            {"watch": NOTIFY_STATUSES, "terminal": NOTIFY_STATUSES[1:], "n": BATCH})).all()
        for inbox_id, run_id in pairs:
            row, run = await s.get(InboxUpdate, inbox_id), await s.get(Run, run_id)
            await _notify(s, row, run)
