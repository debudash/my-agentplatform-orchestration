"""Channels API: the simulator (same inbox path as Telegram), conversation history and channel status."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api.app import db
from yuno.api.identity import current_principal, require
from yuno.channels.adapters import adapter_for
from yuno.channels.inbox import accept_inbound
from yuno.channels.processor import channel_agent
from yuno.channels.simulator import simulator_payload
from yuno.db.models import ChannelMessage, Event
from yuno.domain.models import (
    ChannelMessageOut,
    ChannelStatus,
    ConversationOut,
    InboxAccepted,
    Principal,
    Role,
    SimulatorMessage,
    TelegramStatus,
)

router = APIRouter(prefix="/channels", tags=["channels"])


@router.post("/simulator/messages", status_code=202)
async def simulator_message(body: SimulatorMessage, session: AsyncSession = Depends(db, scope="function"),
                            principal: Principal = Depends(current_principal)) -> InboxAccepted:
    """Send a message as a chat. It goes through the same inbox and processor as a Telegram webhook.

    Only operators may use it. The identity header is trusted because the API listens on 127.0.0.1 only.
    """
    require(principal, Role.operator)
    payload = simulator_payload(body, principal.user)
    message = adapter_for("simulator").parse(payload)
    if message is None:
        raise HTTPException(422, "empty message")
    result = await accept_inbound(session, message, payload)
    return result  # scope="function": the session commits before the 202 is sent, like ingress


@router.get("/conversations")
async def conversations(session: AsyncSession = Depends(db)) -> list[ConversationOut]:
    counts = dict((await session.execute(select(ChannelMessage.chat_key, func.count())
                                         .group_by(ChannelMessage.chat_key))).all())
    latest = (await session.execute(
        select(ChannelMessage).distinct(ChannelMessage.chat_key)
        .order_by(ChannelMessage.chat_key, desc(ChannelMessage.created_at)))).scalars().all()
    out = [ConversationOut(channel=m.channel, chat_key=m.chat_key, message_count=counts[m.chat_key],
                           last_text=m.text[:200], last_at=m.created_at) for m in latest]
    return sorted(out, key=lambda c: c.last_at, reverse=True)


@router.get("/conversations/{chat_key}/messages")
async def conversation_messages(chat_key: str, limit: int = 200,
                                session: AsyncSession = Depends(db)) -> list[ChannelMessageOut]:
    rows = (await session.execute(
        select(ChannelMessage).where(ChannelMessage.chat_key == chat_key)
        .order_by(desc(ChannelMessage.created_at), desc(ChannelMessage.direction)).limit(min(limit, 500))
    )).scalars().all()
    return [ChannelMessageOut.model_validate(m, from_attributes=True) for m in reversed(rows)]


async def _latest_event(session: AsyncSession, type_: str) -> Event | None:
    return (await session.execute(select(Event).where(Event.type == type_, Event.run_id.is_(None))
                                  .order_by(desc(Event.id)).limit(1))).scalar_one_or_none()


@router.get("/status")
async def channel_status(session: AsyncSession = Depends(db)) -> ChannelStatus:
    """What the worker reported at start-up and what registration did. Never returns a secret."""
    reported = await _latest_event(session, "channel_status")
    webhook = await _latest_event(session, "webhook_registered")
    found = await channel_agent(session)
    agent = found[1].name if found else None
    data = reported.data if reported else {}
    return ChannelStatus(simulator_agent=agent, telegram=TelegramStatus(
        configured=bool(data.get("telegram_configured")), allowlist_size=int(data.get("allowlist_size", 0)),
        webhook_registered=webhook is not None, webhook_host=webhook.data.get("host") if webhook else None,
        agent=agent))
