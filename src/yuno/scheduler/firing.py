"""The scheduler tick: claim due schedules, start each Fire Time's Run exactly once, move the schedule on.

Due rows are claimed with SKIP LOCKED, so several workers never fire the same schedule at once. The Run is
created under the unique (schedule_id, fire_time) key in the same transaction that advances next_fire_at,
so a restart or a second worker that sees the same Fire Time cannot start a second Run.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.events import emit
from yuno.db.models import Run, Schedule
from yuno.db.session import session_scope
from yuno.domain.models import Trigger
from yuno.observability.logging import get_logger, log_fields
from yuno.orchestrator import engine
from yuno.scheduler.timing import ScheduleExprError, due_fires, next_fire

log = get_logger("yuno.scheduler")
BATCH = 50
TICK_SECONDS = 2.0
# catch_up "skip" only skips a gap longer than this. A shorter lag is ordinary tick delay, not downtime.
SKIP_GRACE = timedelta(seconds=max(2 * TICK_SECONDS, 10))
UNIQUE_FIRE = "uq_run_schedule_fire"


def _info(schedule: Schedule, **extra: Any) -> dict[str, Any]:
    return {"schedule_id": str(schedule.id), "schedule": schedule.name, **extra}


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at else None


async def tick(now: datetime | None = None) -> int:
    """Fire every due schedule once. Returns how many Runs were started."""
    now = now or engine.now()
    started = 0
    async with session_scope() as s:
        due = (await s.execute(
            select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_fire_at <= now)
            .order_by(Schedule.next_fire_at).limit(BATCH).with_for_update(skip_locked=True))).scalars().all()
        for schedule in due:
            snapshot = (schedule.id, schedule.name, schedule.kind, schedule.expr, schedule.timezone)
            try:
                async with s.begin_nested():  # one schedule's failure never rolls back the others
                    started += await _fire_due(s, schedule, now)
            except Exception as exc:  # noqa: BLE001 - recorded on the schedule, the tick carries on
                await _record_failure(s, snapshot, now, exc)
    return started


async def _record_failure(s: AsyncSession, snapshot: tuple, now: datetime, exc: Exception) -> None:
    """Move a failing schedule past this Fire Time, or disable it if even that is impossible."""
    schedule_id, name, kind, expr, tz = snapshot
    log.exception("schedule fire failed", extra=log_fields(schedule_id=str(schedule_id)))
    try:
        following = None if kind == "once" else next_fire(kind, expr, tz, now)
    except ScheduleExprError:
        following = None
    values: dict[str, Any] = {"next_fire_at": following} if following else {"enabled": False}
    await s.execute(update(Schedule).where(Schedule.id == schedule_id).values(**values))
    await emit(s, None, "schedule_failed", {"schedule_id": str(schedule_id), "schedule": name,
                                            "reason": f"{type(exc).__name__}: {exc}"[:500],
                                            "action": "advanced" if following else "disabled"})


async def _fire_due(s: AsyncSession, schedule: Schedule, now: datetime) -> int:
    kind, expr, tz, first = schedule.kind, schedule.expr, schedule.timezone, schedule.next_fire_at
    try:
        fire_time, count = due_fires(kind, expr, tz, first, now)
        following = None if kind == "once" else next_fire(kind, expr, tz, fire_time)
    except ScheduleExprError as exc:
        schedule.enabled = False
        await emit(s, None, "schedule_failed", _info(schedule, reason=str(exc), action="disabled"))
        return 0

    if schedule.catch_up == "skip" and count > 1 and now - first > SKIP_GRACE:
        schedule.next_fire_at = following
        await emit(s, None, "schedule_skipped", _info(schedule, reason="missed", missed=count,
                                                      next_fire_at=_iso(following)))
        return 0

    # The schedule's creator is its Runs' starter, so they cannot approve those Runs' actions (S7).
    trigger = Trigger(kind="schedule", by=schedule.created_by, ref=str(schedule.id))
    run = await create_scheduled_run(s, schedule, trigger, fire_time, triggered_by=f"schedule:{schedule.name}")
    schedule.last_fired_at = fire_time
    schedule.next_fire_at = following
    if kind == "once":
        schedule.enabled = False
    if run is not None:
        await emit(s, run.id, "schedule_fired", _info(schedule, fire_time=_iso(fire_time), missed=count - 1,
                                                      next_fire_at=_iso(following)))
    return int(run is not None)


async def create_scheduled_run(s: AsyncSession, schedule: Schedule, trigger: Trigger,
                               fire_time: datetime | None = None, triggered_by: str | None = None) -> Run | None:
    """Create the schedule's Run in a savepoint. A duplicate Fire Time creates nothing; a target that can no
    longer run creates nothing and disables the schedule."""
    info = _info(schedule, fire_time=_iso(fire_time))
    target = {f"{schedule.target_kind}_id": schedule.target_id}
    try:
        async with s.begin_nested():
            return await engine.create_run(s, **target, run_input=schedule.input, trigger=trigger,
                                           schedule_id=schedule.id, fire_time=fire_time, triggered_by=triggered_by)
    except IntegrityError as exc:
        if UNIQUE_FIRE not in str(exc.orig):
            raise
        log.info("duplicate fire skipped", extra=log_fields(**info))
        await emit(s, None, "schedule_skipped", {**info, "reason": "duplicate"})
    except engine.RunRejected as exc:
        schedule.enabled = False
        await emit(s, None, "schedule_failed", {**info, "reason": str(exc), "action": "disabled"})
    return None


async def fire_now(s: AsyncSession, schedule: Schedule, by: str) -> Run | None:
    """An operator's fire-now: a Run started immediately, outside the schedule's Fire Times."""
    run = await create_scheduled_run(s, schedule, Trigger(kind="schedule", by=by, ref=str(schedule.id)))
    if run is not None:
        schedule.last_fired_at = engine.now()
        await emit(s, run.id, "schedule_fired", _info(schedule, fire_time=None, fire_now_by=by))
    return run
