"""The scheduler tick: claim due schedules, start each fire time's Run exactly once, move the schedule on.

Due rows are claimed with SKIP LOCKED, so several workers never fire the same schedule at once. The Run is
created under the unique (schedule_id, fire_time) key in the same transaction that advances next_fire_at,
so a restart or a second worker that sees the same fire time cannot start a second Run.
"""

import uuid
from datetime import datetime

from sqlalchemy import select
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


async def tick(now: datetime | None = None) -> int:
    """Fire every due schedule once. Returns how many Runs were started."""
    now = now or engine.now()
    started = 0
    async with session_scope() as s:
        due = (await s.execute(
            select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_fire_at <= now)
            .order_by(Schedule.next_fire_at).limit(BATCH).with_for_update(skip_locked=True))).scalars().all()
        for schedule in due:
            started += await _fire_due(s, schedule, now)
    return started


async def _fire_due(s: AsyncSession, schedule: Schedule, now: datetime) -> int:
    kind, expr, tz = schedule.kind, schedule.expr, schedule.timezone
    info = {"schedule_id": str(schedule.id), "schedule": schedule.name}
    try:
        fire_time, count = due_fires(kind, expr, tz, schedule.next_fire_at, now)
        following = None if kind == "once" else next_fire(kind, expr, tz, fire_time)
    except ScheduleExprError as exc:
        schedule.enabled = False
        await emit(s, None, "schedule_failed", {**info, "reason": str(exc)})
        return 0

    if schedule.catch_up == "skip" and count > 1:
        schedule.next_fire_at = following
        await emit(s, None, "schedule_skipped", {**info, "reason": "missed", "missed": count,
                                                 "next_fire_at": following.isoformat() if following else None})
        return 0

    trigger = Trigger(kind="schedule", by=f"schedule:{schedule.name}", ref=str(schedule.id))
    run = await start_run(s, schedule, trigger, fire_time)
    schedule.last_fired_at = fire_time
    schedule.next_fire_at = following
    if kind == "once":
        schedule.enabled = False
    if run is not None:
        await emit(s, run.id, "schedule_fired", {**info, "fire_time": fire_time.isoformat(), "missed": count - 1,
                                                 "next_fire_at": following.isoformat() if following else None})
    return int(run is not None)


async def start_run(s: AsyncSession, schedule: Schedule, trigger: Trigger,
                    fire_time: datetime | None = None) -> Run | None:
    """Create the schedule's Run in a savepoint. A duplicate fire time or a missing target creates nothing."""
    schedule_id: uuid.UUID = schedule.id
    info = {"schedule_id": str(schedule_id), "schedule": schedule.name,
            "fire_time": fire_time.isoformat() if fire_time else None}
    target = {f"{schedule.target_kind}_id": schedule.target_id}
    try:
        async with s.begin_nested():
            return await engine.create_run(s, **target, run_input=schedule.input, trigger=trigger,
                                           schedule_id=schedule_id, fire_time=fire_time)
    except IntegrityError:  # another worker or an earlier tick already started this fire time
        log.info("duplicate fire skipped", extra=log_fields(**info))
        await emit(s, None, "schedule_skipped", {**info, "reason": "duplicate"})
    except engine.RunRejected as exc:
        await emit(s, None, "schedule_failed", {**info, "reason": str(exc)})
    return None


async def fire_now(s: AsyncSession, schedule: Schedule, by: str) -> Run | None:
    """An operator's fire-now: a Run started immediately, outside the schedule's fire times."""
    run = await start_run(s, schedule, Trigger(kind="schedule", by=by, ref=str(schedule.id)))
    if run is not None:
        schedule.last_fired_at = engine.now()
        await emit(s, run.id, "schedule_fired", {"schedule_id": str(schedule.id), "schedule": schedule.name,
                                                 "fire_time": None, "fire_now_by": by})
    return run
