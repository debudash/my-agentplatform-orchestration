"""The watchdog: a worker tick that ends Runs nobody is driving any more (S3-AC4).

Two cases. A running Step whose lease lapsed has lost its worker: the Step fails (`lease_lost`) and so does the
Run, or it ends `limit_exceeded:time` if it is also past its wall clock. A running Run past its wall-clock limit
(approval waits excluded, A18) ends `limit_exceeded:time` even while its worker is alive and well. Either way the
OpenCode session is aborted. The worker's own final write sees the Step is no longer running and leaves it.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.events import emit
from yuno.db.models import Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import RunStatus, StepStatus
from yuno.observability.logging import get_logger, log_fields
from yuno.orchestrator import engine
from yuno.runtime.opencode import abort_step, reap_stale_slots

log = get_logger("yuno.watchdog")
TICK_SECONDS = 2.0


async def tick() -> None:
    to_abort: list[tuple[uuid.UUID, str | None]] = []
    async with session_scope() as s:
        lapsed = (await s.execute(select(Step).where(Step.status == StepStatus.running,
                                                     Step.lease_until < engine.now())
                                  .with_for_update(skip_locked=True))).scalars().all()
        for step in lapsed:
            run = await s.get(Run, step.run_id, with_for_update=True)
            status, reason = ((RunStatus.limit_exceeded, "time") if engine.past_wall_clock(run)
                              else (RunStatus.failed, "lease_lost"))
            await _end_step(s, step, StepStatus.failed, "lease_lost")
            await emit(s, run.id, "watchdog", {"step": str(step.id), "why": "lease expired", "outcome": reason},
                       step_id=step.id)
            await engine.finish_run(s, run, status, reason)
            to_abort.append((step.id, step.session_id))

        candidates = (await s.execute(select(Run).where(Run.status == RunStatus.running,
                                                        Run.started_at.is_not(None)))).scalars().all()
        for candidate in candidates:
            if not engine.past_wall_clock(candidate):
                continue
            # Steps before their Run, as the worker's final write locks them; nothing here waits on a lock.
            running = (await s.execute(select(Step).where(Step.run_id == candidate.id,
                                                          Step.status == StepStatus.running)
                                       .with_for_update(skip_locked=True))).scalars().all()
            # ISS-085: a running Step locked elsewhere was skipped, yet the Run was finished, so that Step's Agent
            # kept working (and calling tools) for a Run that was over. The Run is now ended only when every one of
            # its running Steps is locked here and ended with it; otherwise the next tick tries again.
            total = (await s.execute(select(func.count()).select_from(Step).where(
                Step.run_id == candidate.id, Step.status == StepStatus.running))).scalar_one()
            if len(running) != total:
                continue
            run = (await s.execute(select(Run).where(Run.id == candidate.id, Run.status == RunStatus.running)
                                   .with_for_update(skip_locked=True))).scalar_one_or_none()
            if run is None:
                continue
            await s.refresh(run)
            for step in running:
                await _end_step(s, step, StepStatus.aborted, "run limit_exceeded:time")
                to_abort.append((step.id, step.session_id))
            await emit(s, run.id, "watchdog", {"why": "wall clock", "seconds": round(engine.run_seconds(run), 1)})
            await engine.finish_run(s, run, RunStatus.limit_exceeded, "time")
    for step_id, session_id in to_abort:
        log.info("watchdog aborting session", extra=log_fields(step_id=str(step_id)))
        await abort_step(step_id, session_id)
    await reap_stale_slots()  # ISS-083: slots whose worker died (lease lapsed) are aborted and retired


async def _end_step(s: AsyncSession, step: Step, status: StepStatus, reason: str) -> None:
    step.status, step.status_reason = status, reason
    step.ended_at, step.lease_until = engine.now(), None
    await emit(s, step.run_id, "step_finished", {"status": status.value, "reason": reason}, step_id=step.id)
