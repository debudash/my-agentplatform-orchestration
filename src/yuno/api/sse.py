"""Live updates: one LISTEN connection per API process fans Postgres NOTIFYs out to SSE subscribers."""

import asyncio
import contextlib
import json
from typing import Any

import asyncpg

from yuno.db.events import CHANNEL
from yuno.observability.logging import get_logger
from yuno.settings import get_settings

log = get_logger("yuno.api.sse")


class Broker:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._conn: asyncpg.Connection | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._listen_forever())

    async def _listen_forever(self) -> None:
        dsn = get_settings().database_url.replace("+asyncpg", "")
        while True:
            try:
                self._conn = await asyncpg.connect(dsn)
                await self._conn.add_listener(CHANNEL, self._on_notify)
                while not self._conn.is_closed():  # noqa: ASYNC110 - poll for a dropped connection
                    await asyncio.sleep(5)
            except (OSError, asyncpg.PostgresError):
                log.warning("LISTEN connection lost; reconnecting")
            await asyncio.sleep(1)

    def _on_notify(self, _conn: Any, _pid: int, _channel: str, payload: str) -> None:
        message = json.loads(payload)
        for queue in list(self._subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(message)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self._conn and not self._conn.is_closed():
            await self._conn.close()


broker = Broker()
