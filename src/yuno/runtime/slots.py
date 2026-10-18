"""Runtime slots: warm agent-runtime workspaces reused across Steps (ISS-070).

A slot is one workspace directory for one static runtime config (Agent version, Skills, model, tool map), at
`/workspace/slots/<config hash>/<n>-<token>`. A Step leases a free slot of its config, or a new one up to the
per-config cap, runs its session there, and releases it. The slot token stands in for the Step in the MCP
header, so nothing in the directory changes between Steps and the runtime keeps its instance warm.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from yuno.db.models import RuntimeSlot
from yuno.db.session import session_scope

SLOT_ROOT = Path("/workspace/slots")


def now() -> datetime:
    return datetime.now(UTC)


class Slot(BaseModel):
    token: str
    config_hash: str
    slot: int
    base_url: str
    directory: str


def _slot(row: RuntimeSlot) -> Slot:
    return Slot(token=row.token, config_hash=row.config_hash, slot=row.slot, base_url=row.base_url,
                directory=row.directory)


async def lease(config_hash: str, base_url: str, step_id: uuid.UUID, lease_seconds: int, cap: int) -> Slot:
    """A free slot of this config for the Step: the lowest free one, else a new one, else wait for one."""
    while True:
        async with session_scope() as s:
            row = (await s.execute(text("""
                SELECT token FROM runtime_slots WHERE config_hash = :h AND (step_id IS NULL OR leased_until < now())
                ORDER BY slot FOR UPDATE SKIP LOCKED LIMIT 1"""), {"h": config_hash})).first()
            until = now() + timedelta(seconds=lease_seconds)
            if row is not None:
                slot = await s.get(RuntimeSlot, row[0])
                slot.step_id, slot.leased_until, slot.last_used_at = step_id, until, now()
                return _slot(slot)
            count, top = (await s.execute(select(func.count(), func.max(RuntimeSlot.slot))
                                          .where(RuntimeSlot.config_hash == config_hash))).one()
            if count < cap:
                token = uuid.uuid4().hex
                number = (top if top is not None else -1) + 1
                directory = str(SLOT_ROOT / config_hash[:16] / f"{number}-{token[:8]}")
                created = (await s.execute(insert(RuntimeSlot).values(
                    token=token, config_hash=config_hash, slot=number, base_url=base_url, directory=directory,
                    step_id=step_id, leased_until=until).on_conflict_do_nothing().returning(RuntimeSlot.token))).first()
                if created is not None:
                    return Slot(token=token, config_hash=config_hash, slot=number, base_url=base_url,
                                directory=directory)
                continue  # another worker took that slot number; look again
        await asyncio.sleep(0.5)  # every slot of this config is busy


async def renew(token: str, step_id: uuid.UUID, lease_seconds: int) -> None:
    async with session_scope() as s:
        await s.execute(update(RuntimeSlot).where(RuntimeSlot.token == token, RuntimeSlot.step_id == step_id)
                        .values(leased_until=now() + timedelta(seconds=lease_seconds)))


async def release(token: str, step_id: uuid.UUID) -> None:
    """The Step is done with the slot; the next Step of the same config may lease it."""
    async with session_scope() as s:
        await s.execute(update(RuntimeSlot).where(RuntimeSlot.token == token, RuntimeSlot.step_id == step_id)
                        .values(step_id=None, leased_until=None, last_used_at=now()))


async def retire(token: str) -> Slot | None:
    """Remove a slot from the pool (its instance is about to be disposed). Returns it, if it existed."""
    async with session_scope() as s:
        row = (await s.execute(delete(RuntimeSlot).where(RuntimeSlot.token == token)
                               .returning(RuntimeSlot))).scalar_one_or_none()
        return _slot(row) if row else None


async def for_step(step_id: uuid.UUID) -> Slot | None:
    async with session_scope() as s:
        row = (await s.execute(select(RuntimeSlot).where(RuntimeSlot.step_id == step_id))).scalar_one_or_none()
        return _slot(row) if row else None


async def take_idle(idle_seconds: int, keep: int) -> list[Slot]:
    """Remove and return the free slots to dispose: unused for `idle_seconds`, or beyond the `keep` most recent.

    Every idle slot is a live OpenCode instance (config, MCP connection, file watcher), so only a few stay warm.
    """
    async with session_scope() as s:
        free = (await s.execute(select(RuntimeSlot).where(RuntimeSlot.step_id.is_(None))
                                .order_by(RuntimeSlot.last_used_at.desc())
                                .with_for_update(skip_locked=True))).scalars().all()
        cutoff = now() - timedelta(seconds=idle_seconds)
        idle = [_slot(r) for n, r in enumerate(free) if n >= keep or r.last_used_at < cutoff]
        if idle:
            await s.execute(delete(RuntimeSlot).where(RuntimeSlot.token.in_([sl.token for sl in idle])))
        return idle
