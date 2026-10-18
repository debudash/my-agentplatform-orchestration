"""S5 unit tests: Telegram parsing, secret checks and the bot token never reaching logs."""

import io
import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from yuno.channels.telegram import TelegramAdapter
from yuno.observability.logging import redact, setup_logging
from yuno.settings import Settings

TOKEN = "987654321:AAH-fake-test-token-0123456789abcdefXYZ"


def adapter(handler) -> TelegramAdapter:  # noqa: ANN001
    settings = Settings(telegram_bot_token=SecretStr(TOKEN), telegram_webhook_secret=SecretStr("s3cret-value"),
                        telegram_allowed_chat_ids="42", telegram_api_base="https://tg.example")
    return TelegramAdapter(settings, transport=httpx.MockTransport(handler))


def test_s5_verify_is_exact_secret_match() -> None:
    a = adapter(lambda r: httpx.Response(200))
    assert a.verify({"x-telegram-bot-api-secret-token": "s3cret-value"})
    assert not a.verify({"x-telegram-bot-api-secret-token": "s3cret-valuX"})
    assert not a.verify({})
    empty = TelegramAdapter(Settings(telegram_webhook_secret=SecretStr("")))
    assert not empty.verify({"x-telegram-bot-api-secret-token": ""}), "no secret configured means reject all"


def test_s5_parse_message_and_ignore_other_updates() -> None:
    a = adapter(lambda r: httpx.Response(200))
    msg = a.parse({"update_id": 5, "message": {"text": "hi", "chat": {"id": 42}, "from": {"id": 42, "username": "u"}}})
    assert msg is not None and (msg.chat_key, msg.external_id, msg.text) == ("telegram:42", "5", "hi")
    assert a.parse({"update_id": 6, "edited_message": {"text": "x", "chat": {"id": 42}}}) is None
    assert a.parse({"update_id": 7, "message": {"chat": {"id": 42}, "sticker": {}}}) is None
    assert a.parse({"nonsense": True}) is None
    assert a.is_allowed("telegram:42") and not a.is_allowed("telegram:43")


async def test_s5_ac6_bot_token_never_logged() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(500, json={"ok": False, "description": "boom"})

    setup_logging("test", level="DEBUG")
    out = io.StringIO()
    logging.getLogger().handlers[0].stream = out
    logging.getLogger("httpx").setLevel(logging.DEBUG)  # even if someone turns request logging back on
    a = adapter(handler)
    with pytest.raises(Exception) as exc:  # noqa: PT011
        await a.send("telegram:42", f"card 4111 1111 1111 1111 and token {TOKEN}")
    logging.getLogger("yuno.test").exception("send failed: %s", exc.value)

    assert sent and TOKEN in str(sent[0].url), "the token is only in the request URL"
    body = json.loads(sent[0].content)
    assert TOKEN not in body["text"] and "4111 1111" not in body["text"], "outbound text is redacted (T7)"
    logged = out.getvalue()
    assert logged, "something was logged"
    assert TOKEN not in logged and TOKEN.split(":")[1] not in logged


def test_s5_ac6_redact_masks_bot_url_pattern() -> None:
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    masked = redact(url)
    assert TOKEN not in masked and "/bot***" in masked
