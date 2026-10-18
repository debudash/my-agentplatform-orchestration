"""The channel simulator: the UI's stand-in for Telegram.

It is reached only through the API, whose operator check trusts the identity header. That is safe only
because the API listens on 127.0.0.1 (in production an auth proxy sets the header); the simulator is not
exposed through the tunnel. Replies are just stored ChannelMessages that the UI reads.
"""

import uuid
from collections.abc import Mapping
from typing import Any

from yuno.channels.base import chat_key
from yuno.domain.models import ChannelName, InboundMessage, SimulatorMessage


def simulator_payload(message: SimulatorMessage, sender: str) -> dict[str, Any]:
    """The raw update the simulator stores, shaped like any channel's webhook body."""
    return {"id": uuid.uuid4().hex, "chat_key": message.chat_key, "text": message.text, "sender": sender}


class SimulatorAdapter:
    name: ChannelName = "simulator"

    @property
    def configured(self) -> bool:
        return True

    @property
    def allowlist_size(self) -> int:
        return 0

    def verify(self, headers: Mapping[str, str]) -> bool:
        return True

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
