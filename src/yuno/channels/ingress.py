"""channel-ingress: the only service the tunnel exposes (ADR 0001, T9).

Its single job: verify the webhook, drop what isn't ours, write the rest to the inbox, then return 200.
Order matters (T1/T2/T4/T5/T8): secret check before anything is parsed or stored; unknown chats are
refused without a database write or model call; the inbox row is committed before the 200 goes back.
"""

import json
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse

from yuno.channels.adapters import adapter_for
from yuno.channels.base import ChannelAdapter
from yuno.channels.inbox import accept_inbound
from yuno.db.session import session_scope
from yuno.observability import tracing
from yuno.observability.logging import get_logger, log_fields, setup_logging

log = get_logger("yuno.channels.ingress")
REFUSAL = "This bot is private."
REFUSAL_EVERY_SECONDS = 3600
_MAX_REFUSAL_ENTRIES = 10_000
# Unknown chats are throttled in memory, not in the database, so a flood of strangers costs no writes (T8).
_last_refusal: OrderedDict[str, float] = OrderedDict()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    setup_logging("ingress")
    adapter_for("telegram")  # registers the token and secret with the redacting logger
    yield


app = FastAPI(title="Yuno channel ingress", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
tracing.setup_tracing("ingress", app)


def _refusal_due(chat_key: str) -> bool:
    now = time.monotonic()
    last = _last_refusal.get(chat_key)
    if last is not None and now - last < REFUSAL_EVERY_SECONDS:
        return False
    _last_refusal[chat_key] = now
    _last_refusal.move_to_end(chat_key)
    while len(_last_refusal) > _MAX_REFUSAL_ENTRIES:
        _last_refusal.popitem(last=False)
    return True


async def _refuse(adapter: ChannelAdapter, chat_key: str) -> None:
    try:
        await adapter.send(chat_key, REFUSAL)
    except Exception as exc:  # noqa: BLE001 - a failed refusal is logged, never retried
        log.warning("refusal not sent", extra=log_fields(chat_key=chat_key, error=str(exc)))


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request, background: BackgroundTasks) -> JSONResponse:
    adapter = adapter_for("telegram")
    if not adapter.verify(request.headers):
        log.warning("webhook rejected: bad secret", extra=log_fields(client=request.client.host if request.client
                                                                       else None))
        return JSONResponse({"ok": False}, status_code=401)
    try:
        payload = json.loads(await request.body())
    except ValueError:
        return JSONResponse({"ok": True, "ignored": "not json"})
    message = adapter.parse(payload) if isinstance(payload, dict) else None
    if message is None:
        return JSONResponse({"ok": True, "ignored": "not a text message"})
    if not adapter.is_allowed(message.chat_key):
        log.info("unknown chat refused", extra=log_fields(chat_key=message.chat_key))
        if _refusal_due(message.chat_key):
            background.add_task(_refuse, adapter, message.chat_key)
        return JSONResponse({"ok": True})
    async with session_scope() as session:
        result = await accept_inbound(session, message, payload)
    # session_scope committed above: the update is durable before Telegram gets its 200 (T5).
    return JSONResponse({"ok": True, "accepted": result.accepted})
