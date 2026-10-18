"""Event Log writes. Each event also NOTIFYs `run_events` so the SSE stream can push it."""

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.models import Event
from yuno.observability.logging import redact_obj

CHANNEL = "run_events"


async def emit(session: AsyncSession, run_id: uuid.UUID | None, type_: str,
               data: dict[str, Any] | None = None, step_id: uuid.UUID | None = None) -> Event:
    event = Event(run_id=run_id, step_id=step_id, type=type_, data=redact_obj(data or {}))
    session.add(event)
    await session.flush()
    payload = json.dumps({"run_id": str(run_id) if run_id else None, "event_id": event.id, "type": type_})
    await session.execute(text("SELECT pg_notify(:c, :p)"), {"c": CHANNEL, "p": payload})
    return event
