"""Inbox processor: a worker tick that turns stored inbound messages into Runs and replies.

Two phases, so a tick never waits for a model:
1. start: claim unprocessed inbox rows with no Run yet, store the inbound ChannelMessage, and either
   handle `/remember` on the spot or start a single-Agent Run whose trigger.ref is the inbox row id.
2. reply: for rows whose Run has finished, store the outbound ChannelMessage from its ChatReply Handoff,
   and mark the row processed. The outbox tick (deliver_replies) sends stored replies and retries failures.
A restart simply resumes every phase from the database (T5).
"""

import uuid
from typing import Any

from sqlalchemy import desc, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.channels.adapters import adapter_for
from yuno.channels.telegram import TelegramAdapter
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


async def _store_out(session: AsyncSession, row: InboxUpdate, reply: str, agent: str | None,
                     run_id: uuid.UUID | None, error: str | None = None) -> str:
    safe = redact(reply)
    session.add(ChannelMessage(channel=row.channel, chat_key=row.chat_key, direction="out", text=safe,
                               agent=agent, run_id=run_id))
    row.processed = True
    row.processed_at = engine.now()
    row.error = error
    return safe


async def _start(session: AsyncSession, row: InboxUpdate) -> tuple[str, str] | None:
    """Phase 1 for one row. Returns (chat_key, reply) when a reply is ready to send now."""
    message: InboundMessage | None = adapter_for(row.channel).parse(row.payload)
    if message is None:
        row.processed, row.processed_at, row.error = True, engine.now(), "unparseable payload"
        return None
    found = await channel_agent(session)
    history = await _recent(session, row.chat_key, get_settings().channel_history_messages)
    inbound = ChannelMessage(channel=row.channel, chat_key=row.chat_key, direction="in", text=redact(message.text),
                             agent=found[1].name if found else None)
    session.add(inbound)
    if found is None:
        return row.chat_key, await _store_out(session, row, "No Agent is connected to this channel.", None, None,
                                              "no channel agent")
    agent, spec = found
    if message.text.strip().lower().startswith("/remember"):
        fact = message.text.strip()[len("/remember"):].strip()
        if not fact:
            return row.chat_key, await _store_out(session, row, "Usage: /remember <fact>", spec.name, None)
        session.add(Memory(scope=MemoryScope.agent, agent_id=agent.id, chat_key=row.chat_key, fact=redact(fact),
                           source=f"human:{row.chat_key}", status=MemoryStatus.active, decided_by=row.chat_key))
        return row.chat_key, await _store_out(session, row, "Saved.", spec.name, None)
    run = await engine.create_run(
        session, agent_id=agent.id,
        run_input={"channel": row.channel, "chat_key": row.chat_key,
                   "message": wrap(row.chat_key, message.text).model_dump(),
                   "recent_conversation": history},
        trigger=Trigger(kind=row.channel, by=row.chat_key, ref=str(row.id)))  # type: ignore[arg-type]
    inbound.run_id = run.id
    row.run_id = run.id
    log.info("chat run started", extra=log_fields(chat_key=row.chat_key, run_id=str(run.id)))
    return None


def _chat_reply(run: Run) -> dict[str, Any] | None:
    state = RunState.model_validate(run.state)
    return next((h.payload for h in reversed(state.handoffs) if h.contract == "ChatReply"), None)


async def _start_triage(session: AsyncSession, row: InboxUpdate, question: str) -> str:
    wf = (await session.execute(select(Workflow).where(Workflow.template == TRIAGE_TEMPLATE,
                                                       Workflow.deleted.is_(False)))).scalars().first()
    if wf is None:
        return "(The decline-triage Workflow is not installed.)"
    run = await engine.create_run(session, workflow_id=wf.id, run_input={"question": question,
                                                                         "requested_via": row.chat_key},
                                  trigger=Trigger(kind=row.channel, by=row.chat_key))  # type: ignore[arg-type]
    return f"Started triage Run {run.id}."


async def _reply(session: AsyncSession, row: InboxUpdate, run: Run) -> tuple[str, str]:
    """Phase 2 for one row whose Run has finished."""
    agent = next(iter(run.agent_versions), None)
    payload = _chat_reply(run) if run.status == RunStatus.completed else None
    if payload is None:
        reply = f"Sorry, I couldn't answer that (Run {run.status})."
        return row.chat_key, await _store_out(session, row, reply, agent, run.id,
                                              f"run {run.status}: {run.status_reason or ''}".strip())
    reply = str(payload.get("reply", ""))
    if payload.get("start_triage"):
        message = adapter_for(row.channel).parse(row.payload)
        reply = f"{reply}\n\n{await _start_triage(session, row, message.text if message else '')}".strip()
    return row.chat_key, await _store_out(session, row, reply, agent, run.id)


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
    telegram: TelegramAdapter = adapter_for("telegram")  # type: ignore[assignment]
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
    terminal = [s.value for s in TERMINAL_RUN_STATUSES]
    async with session_scope() as s:
        ids = (await s.execute(text("""
            SELECT id FROM inbox_updates WHERE NOT processed AND run_id IS NULL
            ORDER BY created_at LIMIT :n"""), {"n": BATCH})).scalars().all()
        await start_rows(s, list(ids))
    async with session_scope() as s:
        pairs = (await s.execute(text("""
            SELECT i.id, r.id FROM inbox_updates i JOIN runs r ON r.id = i.run_id
            WHERE NOT i.processed AND r.status = ANY(:terminal)
            ORDER BY i.created_at FOR UPDATE OF i SKIP LOCKED LIMIT :n"""),
            {"terminal": terminal, "n": BATCH})).all()
        for inbox_id, run_id in pairs:
            row, run = await s.get(InboxUpdate, inbox_id), await s.get(Run, run_id)
            await _reply(s, row, run)
