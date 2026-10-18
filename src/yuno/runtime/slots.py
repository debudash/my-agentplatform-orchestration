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
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.models import RuntimeSlot
from yuno.db.session import session_scope

SLOT_ROOT = Path("/workspace/slots")
# S11 (A16): sandboxed Steps' throwaway workspaces live on the sandbox's own volume, which the standard runtime
# never mounts; the worker mounts both to write slot configs.
SANDBOX_SLOT_ROOT = Path("/sandbox-workspace/slots")


def now() -> datetime:
    return datetime.now(UTC)


class Slot(BaseModel):
    token: str
    config_hash: str
    slot: int
    base_url: str
    directory: str
    session_id: str | None = None


def _slot(row: RuntimeSlot) -> Slot:
    return Slot(token=row.token, config_hash=row.config_hash, slot=row.slot, base_url=row.base_url,
                directory=row.directory, session_id=row.session_id)


async def lease(config_hash: str, base_url: str, step_id: uuid.UUID, lease_seconds: int, cap: int,
                root: Path = SLOT_ROOT, exclusive: bool = False) -> Slot:
    """A free slot of this config for the Step: the lowest free one, else a new one, else wait for one.

    `exclusive`: the runtime holds at most one slot of any config at a time (the shared sandbox, ISS-122).
    """
    while True:
        async with session_scope() as s:
            slot = await _try_lease(s, config_hash, base_url, step_id, lease_seconds, cap, root, exclusive)
        if slot is not None:
            return slot
        await asyncio.sleep(0.5)  # every slot of this config is busy, or the exclusive runtime is


async def _try_lease(s: AsyncSession, config_hash: str, base_url: str, step_id: uuid.UUID, lease_seconds: int,
                     cap: int, root: Path, exclusive: bool) -> Slot | None:
    # ISS-122: sandboxed Steps ran side by side in the one opencode-sandbox, and a Step's bash could read the other's
    # opencode.json, whose slot token let it call sandbox-tools as that Step (stage into its Run, submit its
    # Handoff). Sandboxed slots are retired after their Step, so "no slot on this runtime" means no other Step is
    # there; the advisory lock makes the check and the insert one step across workers.
    if exclusive:
        await s.execute(text("SELECT pg_advisory_xact_lock(hashtext(:u))"), {"u": base_url})
        if (await s.execute(select(RuntimeSlot.token).where(RuntimeSlot.base_url == base_url).limit(1))).first():
            return None
    # ISS-083: a slot whose lease had lapsed counted as free, but its dead worker's session could still be running
    # there and would reach the new Step through the same token. Only released slots are reused now; a lapsed one
    # is aborted and retired by the watchdog (take_stale), so this leases a new slot instead.
    row = (await s.execute(text("""
        SELECT token FROM runtime_slots WHERE config_hash = :h AND step_id IS NULL
        ORDER BY slot FOR UPDATE SKIP LOCKED LIMIT 1"""), {"h": config_hash})).first()
    until = now() + timedelta(seconds=lease_seconds)
    if row is not None:
        slot = await s.get(RuntimeSlot, row[0])
        slot.step_id, slot.leased_until, slot.last_used_at, slot.session_id = step_id, until, now(), None
        return _slot(slot)
    count, top = (await s.execute(select(func.count(), func.max(RuntimeSlot.slot))
                                  .where(RuntimeSlot.config_hash == config_hash))).one()
    if count >= cap:
        return None
    token = uuid.uuid4().hex
    number = (top if top is not None else -1) + 1
    directory = str(root / config_hash[:16] / f"{number}-{token[:8]}")
    created = (await s.execute(insert(RuntimeSlot).values(
        token=token, config_hash=config_hash, slot=number, base_url=base_url, directory=directory,
        step_id=step_id, leased_until=until).on_conflict_do_nothing().returning(RuntimeSlot.token))).first()
    if created is None:  # another worker took that slot number; look again
        return None
    return Slot(token=token, config_hash=config_hash, slot=number, base_url=base_url, directory=directory)


async def renew(token: str, step_id: uuid.UUID, lease_seconds: int) -> None:
    async with session_scope() as s:
        await s.execute(update(RuntimeSlot).where(RuntimeSlot.token == token, RuntimeSlot.step_id == step_id)
                        .values(leased_until=now() + timedelta(seconds=lease_seconds)))


async def set_session(token: str, step_id: uuid.UUID, session_id: str) -> None:
    async with session_scope() as s:
        await s.execute(update(RuntimeSlot).where(RuntimeSlot.token == token, RuntimeSlot.step_id == step_id)
                        .values(session_id=session_id))


async def take_stale() -> list[Slot]:
    """Remove and return leased slots whose lease lapsed: their worker is gone, so their session must be aborted."""
    async with session_scope() as s:
        rows = (await s.execute(select(RuntimeSlot).where(RuntimeSlot.step_id.is_not(None),
                                                          RuntimeSlot.leased_until < now())
                                .with_for_update(skip_locked=True))).scalars().all()
        stale = [_slot(r) for r in rows]
        if stale:
            await s.execute(delete(RuntimeSlot).where(RuntimeSlot.token.in_([sl.token for sl in stale])))
        return stale


async def release(token: str, step_id: uuid.UUID) -> None:
    """The Step is done with the slot; the next Step of the same config may lease it."""
    async with session_scope() as s:
        await s.execute(update(RuntimeSlot).where(RuntimeSlot.token == token, RuntimeSlot.step_id == step_id)
                        .values(step_id=None, leased_until=None, session_id=None, last_used_at=now()))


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
