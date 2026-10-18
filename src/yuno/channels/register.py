"""`python -m yuno.channels.register <public_url>`: point Telegram's webhook at our ingress.

Needs TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET. If the secret is missing it prints a fresh one to put
in .env (ingress must know it too, so it is never invented silently here) and exits without registering.
"""

import asyncio
import secrets
import sys
from urllib.parse import urlsplit

from yuno.channels.telegram import TelegramAdapter, TelegramError
from yuno.db.events import emit
from yuno.db.session import session_scope
from yuno.observability.logging import redact, setup_logging
from yuno.settings import get_settings

WEBHOOK_PATH = "/telegram/webhook"


def webhook_url(public_url: str) -> str:
    url = public_url.rstrip("/")
    return url if url.endswith(WEBHOOK_PATH) else url + WEBHOOK_PATH


async def register(public_url: str) -> int:
    settings = get_settings()
    secret = settings.telegram_webhook_secret.get_secret_value()
    if not settings.telegram_bot_token.get_secret_value():
        print("TELEGRAM_BOT_TOKEN is not set in .env; the channel simulator in the UI works without it.")
        return 2
    if not secret:
        print("TELEGRAM_WEBHOOK_SECRET is not set. Add this line to .env, restart ingress and worker "
              "(`docker compose up -d ingress worker`), then run this again:\n"
              f"TELEGRAM_WEBHOOK_SECRET={secrets.token_urlsafe(32)}")
        return 2
    url = webhook_url(public_url)
    adapter = TelegramAdapter(settings)
    try:
        await adapter.call("setWebhook", {"url": url, "secret_token": secret, "allowed_updates": ["message"]})
    except TelegramError as exc:
        print(redact(f"setWebhook failed: {exc}"))
        return 1
    host = urlsplit(url).hostname
    async with session_scope() as s:
        await emit(s, None, "webhook_registered", {"channel": "telegram", "host": host})
    print(redact(f"Telegram webhook registered: {url} (secret set, updates: message)"))
    return 0


def main() -> None:
    setup_logging("register")
    if len(sys.argv) != 2:
        print("usage: python -m yuno.channels.register <public_url>")
        sys.exit(2)
    sys.exit(asyncio.run(register(sys.argv[1])))


if __name__ == "__main__":
    main()
