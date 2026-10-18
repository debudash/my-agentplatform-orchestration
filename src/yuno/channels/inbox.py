"""The inbox: the one path every verified inbound message takes, from Telegram ingress or the UI simulator.

A message is rate-limited per chat, then written to `inbox_updates` once per (channel, external_id).
The caller commits before acknowledging, so an acknowledged message is never lost (ADR 0001, T4/T5).
"""

import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.events import emit
from yuno.db.models import InboxUpdate
from yuno.domain.models import InboundMessage, InboxAccepted
from yuno.observability.logging import get_logger, log_fields, redact_obj
from yuno.settings import get_settings

log = get_logger("yuno.channels.inbox")


async def hit_rate_counter(session: AsyncSession, key: str, window: str = "minute") -> int:
    """Count one hit for `key` in the current window and return the window's total."""
    return (await session.execute(text(
        "INSERT INTO rate_counters (key, window_start, count) VALUES (:k, date_trunc(:w, now()), 1) "
        "ON CONFLICT (key, window_start) DO UPDATE SET count = rate_counters.count + 1 RETURNING count"),
        {"k": key, "w": window})).scalar_one()


async def accept_inbound(session: AsyncSession, message: InboundMessage, payload: dict[str, Any]) -> InboxAccepted:
    seen = (await session.execute(select(InboxUpdate.id).where(
        InboxUpdate.channel == message.channel, InboxUpdate.external_id == message.external_id))).first()
    if seen:
        return InboxAccepted(accepted=False, chat_key=message.chat_key, reason="duplicate")
    limit = get_settings().channel_rate_per_minute
    if await hit_rate_counter(session, f"inbox:{message.chat_key}") > limit:
        await emit(session, None, "channel_rate_limited", {"chat_key": message.chat_key, "limit_per_minute": limit,
                                                           "external_id": message.external_id})
        log.warning("chat rate-limited", extra=log_fields(chat_key=message.chat_key))
        return InboxAccepted(accepted=False, chat_key=message.chat_key, reason="rate_limited")
    stored = (await session.execute(
        insert(InboxUpdate).values(id=uuid.uuid4(), channel=message.channel, external_id=message.external_id,
                                   chat_key=message.chat_key, payload=redact_obj(payload), processed=False)
        .on_conflict_do_nothing(constraint="uq_inbox_channel_external").returning(InboxUpdate.id))).first()
    if stored is None:  # a concurrent delivery of the same update won the insert
        return InboxAccepted(accepted=False, chat_key=message.chat_key, reason="duplicate")
    return InboxAccepted(accepted=True, chat_key=message.chat_key)
