"""The registered channel adapters, by name. A new channel adds one entry here."""

from functools import cache

from yuno.channels.base import ChannelAdapter
from yuno.channels.simulator import SimulatorAdapter
from yuno.channels.telegram import TelegramAdapter


@cache
def adapter_for(channel: str) -> ChannelAdapter:
    match channel:
        case "telegram":
            return TelegramAdapter()
        case "simulator":
            return SimulatorAdapter()
    raise KeyError(f"unknown channel {channel!r}")
