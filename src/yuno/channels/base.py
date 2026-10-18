"""The channel adapter interface. Adding a messaging channel means implementing this, nothing else.

An adapter verifies that a webhook really came from the channel, parses it into an InboundMessage,
says whether a chat may talk to the platform, and sends replies. Ingress, the inbox and the processor
are shared by every channel, so a new adapter changes no agent or orchestration code.
"""

from collections.abc import Mapping
from typing import Any, Protocol

from yuno.domain.models import InboundMessage


class ChannelAdapter(Protocol):
    name: str

    def verify(self, headers: Mapping[str, str], body: bytes = b"") -> bool:
        """True only if the request proves it came from the channel (a shared secret, or an HMAC of body)."""

    def parse(self, payload: dict[str, Any]) -> InboundMessage | None:
        """The text message in this update, or None for updates we ignore."""

    def is_allowed(self, chat_key: str) -> bool:
        """Whether this chat may reach an Agent at all."""

    async def send(self, chat_key: str, text: str) -> None:
        """Deliver a reply. Implementations redact the text first."""


def chat_key(channel: str, chat_id: object) -> str:
    return f"{channel}:{chat_id}"


def chat_id(key: str) -> str:
    return key.split(":", 1)[1]
