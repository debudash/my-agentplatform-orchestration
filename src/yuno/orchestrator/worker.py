"""The worker process: claims queued Steps and drives them through the agent runtime.

Each Step: lease a runtime slot, open a fresh OpenCode session, prompt it, renew the lease while it runs, watch
for cancellation, Step limits and the Step timeout, re-prompt if the Agent ended without a Handoff, then route.
Other periodic jobs (executor, scheduler, inbox, watchdog) register as ticks and share the same loop.
"""

import asyncio
import contextlib
import functools
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select, text, update

from yuno.db.events import emit
from yuno.db.models import AgentVersion, Event, Handoff, Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import (
    TERMINAL_RUN_STATUSES,
    AgentSpec,
    GatewayErrorCode,
    GatewayLimit,
    Limits,
    RunState,
    RunStatus,
    RuntimeProfile,
    SkillCall,
    StepFailure,
    StepStatus,
    StopVerdict,
)
from yuno.observability import tracing
from yuno.observability.logging import get_logger, log_fields, run_id_var, setup_logging, step_id_var
from yuno.orchestrator import engine, prompts
from yuno.runtime.opencode import RuntimeSession, StepOutcome, StepSpec, runtime_for
from yuno.settings import get_settings

log = get_logger("yuno.worker")
Tick = Callable[[], Awaitable[None]]
TICKS: list[tuple[str, float, Tick]] = []
MemoryHook = Callable[[AgentSpec, Run], Awaitable[str]]
SkillHook = Callable[[AgentSpec, Run], Awaitable[list]]
InputHook = Callable[[AgentSpec, Run], Awaitable[dict[str, Any]]]
memory_section_for: MemoryHook | None = None  # trusted memory, appended to the system prompt
step_input_extra_for: InputHook | None = None  # untrusted data (e.g. chat history), added to the Step input
skills_for: SkillHook | None = None


def register_tick(name: str, every_seconds: float, fn: Tick) -> None:
    TICKS.append((name, every_seconds, fn))


async def claim_step() -> uuid.UUID | None:
    settings = get_settings()
    async with session_scope() as s:
        # ISS-081: this locked the Step, then waited for its Run, while a cancel (or finish_run) held the Run and
        # waited to abort that queued Step: a deadlock, whose error then killed the worker loop. The claim now
        # takes the Run first, like cancel and finish_run, and both locks SKIP LOCKED, so it never waits; the Step
        # -then-Run lockers (the worker's final write, the watchdog) only lock running Steps, never a queued one.
        row = (await s.execute(text("""
            SELECT s.id, s.run_id FROM steps s JOIN runs r ON r.id = s.run_id
            WHERE s.status = 'queued' AND r.status IN ('queued', 'running')
            ORDER BY s.created_at LIMIT 1
            FOR UPDATE OF r SKIP LOCKED"""))).first()
        if row is None:
            return None
        locked = (await s.execute(text("SELECT id FROM steps WHERE id = :id AND status = 'queued' "
                                       "FOR UPDATE SKIP LOCKED"), {"id": row[0]})).first()
        if locked is None:
            return None
        step = await s.get(Step, row[0])
        run = await s.get(Run, row[1])
        step.status = StepStatus.running
        step.started_at = engine.now()
        step.lease_until = engine.now() + timedelta(seconds=settings.lease_seconds)
        if run.status == RunStatus.queued:
            run.status = RunStatus.running
            run.started_at = run.started_at or engine.now()
            # ISS-022: the Run turned running here without an event, so SSE clients kept showing it queued until
            # some later event triggered a reload. Emitting run_started makes the change visible live.
            await emit(s, run.id, "run_started", {"status": RunStatus.running.value})
        return step.id


async def _load(step_id: uuid.UUID) -> tuple[Step, Run, AgentSpec]:
    async with session_scope() as s:
        step = await s.get(Step, step_id)
        run = await s.get(Run, step.run_id)
        version = await s.get(AgentVersion, step.agent_version_id)
        return step, run, AgentSpec.model_validate(version.spec)


async def _set_step(step_id: uuid.UUID, **values) -> None:  # noqa: ANN003
    async with session_scope() as s:
        step = await s.get(Step, step_id)
        for k, v in values.items():
            setattr(step, k, v)


async def _hold_lease(step_id: uuid.UUID) -> None:
    """Renew a Step's lease while its runtime session is being created; `_supervise` renews it after that."""
    lease = get_settings().lease_seconds
    while True:
        await asyncio.sleep(lease / 3)
        async with session_scope() as s:
            await s.execute(update(Step).where(Step.id == step_id, Step.status == StepStatus.running)
                            .values(lease_until=engine.now() + timedelta(seconds=lease)))


async def _has_handoff(step_id: uuid.UUID) -> bool:
    async with session_scope() as s:
        return (await s.execute(select(Handoff.id).where(Handoff.step_id == step_id))).first() is not None


# Events the tools server records when a Step must stop, and the verdict each one means.
STOP_EVENTS = {"limit_hit": StopVerdict.tool_calls, "handoff_retries_exhausted": StopVerdict.no_valid_handoff}
VERDICTS = {StopVerdict.cancelled: (RunStatus.cancelled, "cancelled"),
            StopVerdict.timeout: (RunStatus.limit_exceeded, "step_timeout"),
            StopVerdict.tool_calls: (RunStatus.limit_exceeded, "tool_calls"),
            StopVerdict.taken_over: (RunStatus.failed, "lease_lost"),
            StopVerdict.run_ended: (RunStatus.failed, "run ended"),  # _finish_step sees the ended Run, aborts
            StopVerdict.no_valid_handoff: (RunStatus.failed, "no valid handoff")}


async def _stop_event(run_id: uuid.UUID, step_id: uuid.UUID) -> StopVerdict | None:
    """A verdict the tools server recorded: the tool-call limit hit, or the handoff retries used up."""
    async with session_scope() as s:
        kinds = set((await s.execute(select(Event.type).where(
            Event.run_id == run_id, Event.step_id == step_id, Event.type.in_(STOP_EVENTS)))).scalars())
    # ISS-072: admit() refused calls over max_tool_calls_per_step but nothing ended the Step, so the Agent carried
    # on and the Run completed. The limit_hit event is now a stop verdict: the worker aborts the session and ends
    # the Run as limit_exceeded:tool_calls (and admit refuses submit_handoff once the limit is hit).
    return next((verdict for kind, verdict in STOP_EVENTS.items() if kind in kinds), None)


_faulted: set[uuid.UUID] = set()


async def _supervise(step_id: uuid.UUID, run_id: uuid.UUID, task: asyncio.Task, deadline: float,
                     renew: Callable[[], Awaitable[None]]) -> StopVerdict | None:
    """Renew the lease while the runtime works. Returns why we must stop it (cancelled, timeout, ...), if so."""
    settings = get_settings()
    loop = asyncio.get_running_loop()
    while not task.done():
        await asyncio.wait({task}, timeout=min(1.0, settings.lease_seconds / 3))  # S3-AC3: a cancel is seen in 1 s
        if task.done():
            break
        async with session_scope() as s:
            run = await s.get(Run, run_id)
            step = await s.get(Step, step_id)
            if step.status != StepStatus.running:  # the watchdog took it over
                return StopVerdict.taken_over
            if RunStatus(run.status) in TERMINAL_RUN_STATUSES:  # ISS-085: the Run ended elsewhere; stop its Agent
                return StopVerdict.run_ended
            step.lease_until = engine.now() + timedelta(seconds=settings.lease_seconds)
            fault = (run.state.get("input") or {}).get("_yuno_test_fault")
            if settings.test_fault_injection and fault == "supervise" and step_id not in _faulted:
                _faulted.add(step_id)  # tests only (TEST_FAULT_INJECTION): an unexpected error, once per Step
                raise RuntimeError("injected supervise fault")
            if run.cancel_requested:
                return StopVerdict.cancelled
        await renew()  # the runtime slot's lease, alongside the Step's
        verdict = await _stop_event(run_id, step_id)
        if verdict:
            return verdict
        if loop.time() > deadline:
            return StopVerdict.timeout
    return None


async def _record_skills(run_id: uuid.UUID, step_id: uuid.UUID, spec: StepSpec, calls: list[SkillCall],
                         seen: set[str]) -> None:
    """S10: OpenCode's built-in `skill` tool bypasses our MCP server, so its calls are read from the session."""
    versions = {f.name: f.version for f in spec.skills}
    new = [c for c in calls if c.status == "completed" and c.call_id not in seen]
    if not new:
        return
    async with session_scope() as s:
        for call in new:
            seen.add(call.call_id)
            at = call.started_at.isoformat() if call.started_at else None
            await emit(s, run_id, "skill_loaded", {"skill": call.skill, "version": versions.get(call.skill),
                                                   "at": at}, step_id=step_id)


def _classify(outcome: StepOutcome) -> tuple[RunStatus, str] | None:
    """Map a runtime error to a Run outcome by the gateway's typed code. None means 'not fatal by itself'."""
    if not outcome.error:
        return None
    match outcome.gateway_error:
        case GatewayErrorCode.budget_exceeded:
            return RunStatus.limit_exceeded, (outcome.gateway_limit or GatewayLimit.cost).value
        case GatewayErrorCode.rate_limited:  # the runtime's own retries ran out against the Agent's call rate
            return RunStatus.limit_exceeded, GatewayLimit.rate_limited.value
        case GatewayErrorCode.cassette_miss | GatewayErrorCode.policy:
            return RunStatus.failed, outcome.gateway_error.value
    return RunStatus.failed, f"runtime error: {outcome.error_kind}"


async def _fail_before_start(step_id: uuid.UUID, reason: str) -> None:
    async with session_scope() as s:
        step = await s.get(Step, step_id, with_for_update=True)
        run = await s.get(Run, step.run_id, with_for_update=True)
        step.status, step.status_reason, step.ended_at, step.lease_until = StepStatus.failed, reason, engine.now(), None
        await emit(s, run.id, "step_finished", {"status": step.status, "reason": reason}, step_id=step.id)
        await engine.finish_run(s, run, RunStatus.failed, reason)


async def execute_step(step_id: uuid.UUID) -> None:
    loop = asyncio.get_running_loop()
    step, run, agent = await _load(step_id)
    run_id_var.set(str(run.id))
    step_id_var.set(str(step.id))
    limits = Limits(**run.limits).merged_with(agent.limits, engine.platform_ceiling())
    timeout = float(limits.effective("step_timeout_seconds"))
    # ISS-074: the Step timeout clock started after the runtime session was created, so a slow session start (a cold
    # instance took 6-14 s) was free time on top of step_timeout_seconds. The deadline is now fixed when the worker
    # starts the Step, and creating the session counts against it.
    deadline = loop.time() + timeout
    state = RunState.model_validate(run.state)
    memory = await memory_section_for(agent, run) if memory_section_for else ""
    extra = await step_input_extra_for(agent, run) if step_input_extra_for else None
    try:
        skills = await skills_for(agent, run) if skills_for else []
    except StepFailure as failure:  # S10 (ISS-066): e.g. a pinned Skill version that no longer exists
        await _fail_before_start(step_id, failure.reason)
        return
    spec = StepSpec(step_id=str(step.id), agent=agent, system_prompt=prompts.system_prompt(agent), step_system=memory,
                    user_message=prompts.step_input(state, step.node_id, extra), timeout_seconds=timeout,
                    skills=skills)
    runtime = runtime_for(agent)
    async with session_scope() as s:
        await emit(s, run.id, "step_started", {"node": step.node_id, "agent": agent.name, "model": agent.model,
                                               "runtime": agent.runtime_profile.value,
                                               "trace_id": tracing.current_trace_id()}, step_id=step.id)
    session: RuntimeSession | None = None
    task: asyncio.Task | None = None
    stop_reason: tuple[RunStatus, str] | None = None
    clean = False  # the session ended by itself with a Handoff: only then may its slot serve another Step
    skills_seen: set[str] = set()
    try:
        holding = asyncio.create_task(_hold_lease(step.id))  # ISS-122: a sandboxed Step may wait for its turn
        try:
            session = await asyncio.wait_for(runtime.create_session(spec), timeout=max(deadline - loop.time(), 0.1))
        finally:
            holding.cancel()
        await _set_step(step.id, session_id=session.session_id, runtime=agent.runtime_profile.value)
        text_ = spec.user_message
        retries = limits.effective("handoff_retries")
        for attempt in range(retries + 1):
            task = asyncio.create_task(runtime.prompt(session, spec, text_))
            verdict = await _supervise(step.id, run.id, task, deadline,
                                       functools.partial(runtime.renew, session, step.id))
            if verdict:
                task.cancel()
                with contextlib.suppress(Exception):
                    await runtime.abort(session)
                with contextlib.suppress(BaseException):
                    await task
                async with session_scope() as s:
                    await emit(s, run.id, "runtime_aborted", {"reason": verdict, "session": session.session_id},
                               step_id=step.id)
                stop_reason = VERDICTS[verdict]
                break
            outcome = task.result()
            await _record_skills(run.id, step.id, spec, outcome.skills, skills_seen)
            await _set_step(step.id, handoff_attempts=attempt + 1)
            verdict = await _stop_event(run.id, step.id)
            if verdict == StopVerdict.tool_calls:
                stop_reason = VERDICTS[verdict]
                break
            if await _has_handoff(step.id):
                clean = True
                break
            fatal = _classify(outcome)
            if fatal:
                stop_reason = fatal
                break
            if attempt == retries or verdict:
                stop_reason = VERDICTS[StopVerdict.no_valid_handoff]
                break
            async with session_scope() as s:
                await emit(s, run.id, "handoff_reminder", {"attempt": attempt + 1}, step_id=step.id)
            text_ = prompts.HANDOFF_REMINDER
    except TimeoutError:  # the session did not start before the Step's deadline
        stop_reason = VERDICTS[StopVerdict.timeout]
    except httpx.HTTPError as exc:
        log.exception("runtime call failed")
        runtime.mark_cold()  # ISS-080: the server may have restarted; warm it up before its next Step
        stop_reason = (RunStatus.failed, f"runtime unavailable: {type(exc).__name__}")
    finally:
        # ISS-082: any other exception (a database error in _supervise, CancelledError at shutdown) reached here
        # with no stop reason, so the slot went back to the pool while its prompt was still running, and the next
        # Step got the same token: the old session's tool calls landed on it. Now only a clean Handoff returns the
        # slot; on every other path the prompt is cancelled, the session aborted and the slot retired.
        if session is not None and task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(Exception):
                await runtime.abort(session)
            with contextlib.suppress(BaseException):
                await task
        if session is not None:
            # ISS-067: loads were read only from a finished prompt, so a Step cut off by timeout, cancel, takeover
            # or a runtime error lost them, and the event time was when we read them. Read the session once more
            # before release (seen call IDs aren't repeated); each load carries the runtime's own start time (`at`).
            if spec.skills:
                with contextlib.suppress(Exception):
                    await _record_skills(run.id, step.id, spec, await runtime.skill_calls(session), skills_seen)
            with contextlib.suppress(Exception):
                await runtime.release(session, step.id, reusable=clean and stop_reason is None)
    await _finish_step(step_id, stop_reason)


async def _finish_step(step_id: uuid.UUID, stop_reason: tuple[RunStatus, str] | None) -> None:
    async with session_scope() as s:
        step = await s.get(Step, step_id, with_for_update=True)
        run = await s.get(Run, step.run_id, with_for_update=True)
        # ISS-073: the worker wrote its outcome over a Step the watchdog had already ended (and over its Run's
        # reason), because the final write checked only its own stop reason. Holding the Step's row lock, every
        # write now requires the Step to still be running, so a Step someone else finished stays as they left it.
        if step.status != StepStatus.running:
            log.info("step already finished elsewhere", extra=log_fields(status=step.status))
            return
        step.ended_at = engine.now()
        step.lease_until = None
        if RunStatus(run.status) in TERMINAL_RUN_STATUSES:
            step.status, step.status_reason = StepStatus.aborted, f"run {run.status}"
            await emit(s, run.id, "step_finished", {"status": step.status, "reason": step.status_reason},
                       step_id=step.id)
            return
        if stop_reason is None:
            step.status = StepStatus.submitted
            await emit(s, run.id, "step_finished", {"status": "submitted", "tokens_in": step.tokens_in,
                                                    "tokens_out": step.tokens_out, "cost_usd": float(step.cost_usd),
                                                    "tool_calls": step.tool_calls}, step_id=step.id)
            if run.cancel_requested:
                await engine.finish_run(s, run, RunStatus.cancelled, await engine.cancel_reason(s, run.id))
            else:
                await engine.advance(s, run, step)
            return
        status, reason = stop_reason
        if status == RunStatus.cancelled:
            reason = await engine.cancel_reason(s, run.id)
        step.status = StepStatus.timed_out if reason == "step_timeout" else \
            StepStatus.aborted if status == RunStatus.cancelled else StepStatus.failed
        step.status_reason = reason
        await emit(s, run.id, "step_finished", {"status": step.status, "reason": reason}, step_id=step.id)
        await engine.finish_run(s, run, status, reason)


async def _tick_loop(name: str, every: float, fn: Tick) -> None:
    while True:
        try:
            await fn()
        except Exception:  # noqa: BLE001 - keep the worker alive; the failure is logged
            log.exception("tick failed", extra=log_fields(tick=name))
        await asyncio.sleep(every)


async def step_loop(concurrency: int) -> None:
    settings = get_settings()
    running: set[asyncio.Task] = set()
    while True:
        running = {t for t in running if not t.done()}
        if len(running) < concurrency:
            try:
                step_id = await claim_step()
            except Exception:  # noqa: BLE001 - a failed claim (lock conflict, DB blip) must not stop the worker
                log.exception("claim failed")
                step_id = None
            if step_id is not None:
                running.add(asyncio.create_task(_guarded(step_id)))
                continue
        await asyncio.sleep(settings.worker_poll_seconds)


async def _trace_of(step_id: uuid.UUID) -> tuple[str, uuid.UUID]:
    async with session_scope() as s:
        step = await s.get(Step, step_id)
        return (await s.get(Run, step.run_id)).trace_id, step.run_id


async def _guarded(step_id: uuid.UUID) -> None:
    try:
        # S12: the Step runs inside its span in the Run's trace, so OpenCode, gateway and tools calls carry it.
        trace_id, run_id = await _trace_of(step_id)
        with tracing.step_span("step", trace_id, run_id, step_id):
            await execute_step(step_id)
    except Exception:
        log.exception("step crashed", extra=log_fields(step_id=str(step_id)))
        await _finish_step(step_id, (RunStatus.failed, "worker error"))


async def main(concurrency: int = 4) -> None:
    setup_logging("worker")
    tracing.setup_tracing("worker")
    from yuno.orchestrator import plugins  # noqa: F401  (registers ticks and hooks)

    log.info("worker starting", extra=log_fields(ticks=[t[0] for t in TICKS]))
    await asyncio.gather(_warm_up(), step_loop(concurrency), *(_tick_loop(n, e, f) for n, e, f in TICKS))


async def _warm_up() -> None:
    """Warm both runtimes at start (ISS-080; the sandbox since S11), retrying until OpenCode answers; Steps also
    wait for it."""
    for runtime in (runtime_for(AgentSpec(name="warm-up")),
                    runtime_for(AgentSpec(name="warm-up", runtime_profile=RuntimeProfile.sandboxed))):
        for _ in range(60):
            try:
                await runtime.ensure_warm()
                break
            except httpx.HTTPError:
                log.warning("runtime warm-up failed, retrying", extra=log_fields(runtime=runtime.base_url))
                await asyncio.sleep(2)
