"""Telegram adapter (ADR 0001). The bot token is in every API URL, so URLs are never logged."""

import hmac
from collections.abc import Mapping
from typing import Any

import httpx

from yuno.channels.base import chat_id, chat_key
from yuno.domain.models import ChannelName, InboundMessage
from yuno.observability.logging import get_logger, log_fields, redact, register_secret
from yuno.settings import Settings, get_settings

log = get_logger("yuno.channels.telegram")
SECRET_HEADER = "x-telegram-bot-api-secret-token"  # noqa: S105 - a header name, not a secret
MAX_TEXT = 4000  # Telegram's limit is 4096 characters


class TelegramError(Exception):
    """A Bot API call failed. The message never contains the request URL."""


class TelegramAdapter:
    name: ChannelName = "telegram"

    def __init__(self, settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings or get_settings()
        self._token = self.settings.telegram_bot_token.get_secret_value()
        self._secret = self.settings.telegram_webhook_secret.get_secret_value()
        register_secret(self._token)
        register_secret(self._secret)
        self._allowed = {chat_key(self.name, c) for c in self.settings.allowed_chat_ids}
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self._token and self._secret)

    @property
    def allowlist_size(self) -> int:
        return len(self._allowed)

    def verify(self, headers: Mapping[str, str]) -> bool:
        given = {k.lower(): v for k, v in headers.items()}.get(SECRET_HEADER, "")
        if not self._secret or not given:
            return False
        return hmac.compare_digest(given.encode(), self._secret.encode())

    def parse(self, payload: dict[str, Any]) -> InboundMessage | None:
        message = payload.get("message")
        update_id = payload.get("update_id")
        if not isinstance(message, dict) or update_id is None:
            return None
        text = message.get("text")
        chat = (message.get("chat") or {}).get("id")
        if not isinstance(text, str) or chat is None:
            return None
        sender = message.get("from") or {}
        return InboundMessage(channel=self.name, chat_key=chat_key(self.name, chat), external_id=str(update_id),
                              text=text, sender=str(sender.get("username") or sender.get("id") or ""))

    def is_allowed(self, key: str) -> bool:
        return key in self._allowed

    async def call(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self._token:
            raise TelegramError("TELEGRAM_BOT_TOKEN is not set")
        url = f"{self.settings.telegram_api_base}/bot{self._token}/{method}"
        async with httpx.AsyncClient(timeout=10.0, transport=self._transport) as client:
            try:
                resp = await client.post(url, json=body)
            except httpx.HTTPError as exc:  # the exception text can hold the URL; keep only its type
                raise TelegramError(f"{method} failed: {type(exc).__name__}") from None
        data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code != 200 or not data.get("ok"):
            raise TelegramError(redact(f"{method} failed: HTTP {resp.status_code} {data.get('description', '')}"))
        return data

    async def send(self, key: str, text: str) -> None:
        safe = redact(text)[:MAX_TEXT]
        await self.call("sendMessage", {"chat_id": chat_id(key), "text": safe})
        log.info("telegram reply sent", extra=log_fields(chat_key=key, chars=len(safe)))
