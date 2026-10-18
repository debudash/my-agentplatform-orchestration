"""Resolving which Step a tool call belongs to, and the checks every tool call passes through."""

import time
import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select, update

from yuno.db.events import emit
from yuno.db.models import AgentVersion, Event, Run, RuntimeSlot, Step, ToolCall
from yuno.db.session import session_scope
from yuno.domain.models import AgentSpec, Limits, StepStatus, ToolError, ToolErrorCode, ToolResult
from yuno.observability import tracing
from yuno.observability.logging import redact_obj
from yuno.settings import get_settings


class StepContext(BaseModel):
    """The Step a tool call belongs to, and the limits that apply to it."""

    step_id: uuid.UUID
    run_id: uuid.UUID
    node_id: str
    agent: AgentSpec
    agent_version_id: uuid.UUID
    limits: Limits
    agent_id: uuid.UUID | None = None


class ToolDenied(Exception):
    def __init__(self, code: ToolErrorCode, message: str):
        self.code, self.message = code, message


async def load_step_context(step_header: str | None) -> StepContext:
    if not step_header:
        raise ToolDenied(ToolErrorCode.NOT_ALLOWED, "tool called outside a Step")
    async with session_scope() as s:
        # ISS-070: the header holds the runtime slot's token; the slot says which Step is leasing it right now.
        slot = await s.get(RuntimeSlot, step_header)
        if slot is None or slot.step_id is None:
            raise ToolDenied(ToolErrorCode.NOT_ALLOWED, "no Step is running in this runtime slot")
        step = await s.get(Step, slot.step_id)
        if step is None:
            raise ToolDenied(ToolErrorCode.NOT_ALLOWED, "unknown Step")
        if step.status != StepStatus.running:
            raise ToolDenied(ToolErrorCode.NOT_ALLOWED, f"Step is {step.status}, not running")
        version = await s.get(AgentVersion, step.agent_version_id)
        run = await s.get(Run, step.run_id)
        agent = AgentSpec.model_validate(version.spec)
        settings = get_settings()
        ceiling = Limits(max_tool_calls_per_step=settings.ceiling_max_tool_calls_per_step)
        limits = Limits(**run.limits).merged_with(agent.limits, ceiling)
        return StepContext(step_id=step.id, run_id=step.run_id, node_id=step.node_id, agent=agent,
                           agent_version_id=version.id, limits=limits, agent_id=version.agent_id)


async def admit(ctx: StepContext, tool: str) -> None:
    """Allowlist, deny list, cancellation and the per-Step tool-call limit, enforced in code."""
    if tool in ctx.agent.denied_tools or (tool not in ctx.agent.tools and tool != "submit_handoff"):
        raise ToolDenied(ToolErrorCode.NOT_ALLOWED, f"tool {tool!r} is not in this Agent's allowlist")
    refusal: ToolDenied | None = None
    async with session_scope() as s:
        if (await s.execute(select(Run.cancel_requested).where(Run.id == ctx.run_id))).scalar():
            # S3-AC3: between tool calls, a cancelled Run's Agent gets a typed refusal and stops.
            raise ToolDenied(ToolErrorCode.CANCELLED, "the Run was cancelled; stop now")
        count = (await s.execute(update(Step).where(Step.id == ctx.step_id)
                                 .values(tool_calls=Step.tool_calls + 1).returning(Step.tool_calls))).scalar_one()
        limit = ctx.limits.max_tool_calls_per_step
        if tool == "submit_handoff":
            hit = (await s.execute(select(Event.id).where(Event.run_id == ctx.run_id, Event.step_id == ctx.step_id,
                                                          Event.type == "limit_hit"))).first()
            if hit:
                refusal = ToolDenied(ToolErrorCode.LIMIT_EXCEEDED, f"tool-call limit {limit} reached; the Step ended")
        elif limit is not None and count > limit:
            # ISS-072: limit_hit was emitted in the transaction the refusal then rolled back, so the limit left no
            # trace and the Step went on. It is now committed before the refusal is raised, and the worker stops the
            # Step on it (orchestrator/worker._stop_event).
            await emit(s, ctx.run_id, "limit_hit", {"limit": "tool_calls", "value": limit}, step_id=ctx.step_id)
            refusal = ToolDenied(ToolErrorCode.LIMIT_EXCEEDED, f"tool-call limit {limit} reached for this Step")
    if refusal is not None:
        raise refusal


async def record(ctx: StepContext | None, tool: str, args: dict[str, Any], result: ToolResult,
                 started: float, attempts: int = 1) -> None:
    if ctx is None:
        return
    # ISS-021: tool-call rows stored args and results verbatim while their events were redacted, so a secret the
    # model put in an argument, or a tool returned, reached the database. Both now pass through redact_obj, the
    # same function the Event Log uses.
    async with session_scope() as s:
        s.add(ToolCall(run_id=ctx.run_id, step_id=ctx.step_id, tool=tool, args=redact_obj(args),
                       result=redact_obj(result.model_dump(mode="json")), ok=result.ok,
                       error_code=result.error.code if result.error else None, evidence_id=result.evidence_id,
                       injection_suspected=any(u.injection_suspected for u in result.untrusted_text),
                       attempts=attempts, duration_ms=int((time.monotonic() - started) * 1000)))
        await emit(s, ctx.run_id, "tool_call", {
            "tool": tool, "args": args, "ok": result.ok, "evidence_id": result.evidence_id,
            "error": result.error.model_dump() if result.error else None,
            "injection_suspected": any(u.injection_suspected for u in result.untrusted_text),
            "trace_id": tracing.current_trace_id()}, step_id=ctx.step_id)


def error(code: ToolErrorCode, message: str, retryable: bool = False) -> ToolResult:
    return ToolResult(ok=False, error=ToolError(code=code, message=message, retryable=retryable))
