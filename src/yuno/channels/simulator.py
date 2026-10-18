"""The channel simulator: the UI's stand-in for Telegram. It is reached only through the authenticated API,
so verification is the API's identity check, and replies are just stored ChannelMessages."""

import uuid
from collections.abc import Mapping
from typing import Any

from yuno.channels.base import chat_key
from yuno.domain.models import InboundMessage, SimulatorMessage


class SimulatorAdapter:
    name = "simulator"

    def verify(self, headers: Mapping[str, str], body: bytes = b"") -> bool:
        return True

    def payload(self, message: SimulatorMessage, sender: str) -> dict[str, Any]:
        return {"id": uuid.uuid4().hex, "chat_key": message.chat_key, "text": message.text, "sender": sender}

    def parse(self, payload: dict[str, Any]) -> InboundMessage | None:
        if not isinstance(payload.get("text"), str) or not payload.get("chat_key") or not payload.get("id"):
            return None
        return InboundMessage(channel=self.name, chat_key=chat_key(self.name, payload["chat_key"]),
                              external_id=str(payload["id"]), text=payload["text"],
                              sender=str(payload.get("sender", "")))

    def is_allowed(self, key: str) -> bool:
        return True

    async def send(self, key: str, text: str) -> None:
        return None  # the UI reads the stored outbound ChannelMessage
