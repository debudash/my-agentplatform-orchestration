"""Interaction Rules (decision A24): a non-autonomous Tool call waits inside its Step for a human decision.

The call becomes a `tool_call` Proposed Action. The Run keeps running; the tool polls the row until it is
approved (the body runs), rejected or cancelled, or the wait runs out (NOT_APPROVED). Side-effecting Tools never
come here: they keep the propose -> approve -> execute path. The wait is added to the Run's approval wait, so it
does not count against the wall-clock limit (A18).
"""

import asyncio
import time
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update

from yuno.db.events import emit
from yuno.db.models import Approval, ProposedAction, Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import (
    SIDE_EFFECTING_TOOLS,
    AgentSpec,
    ProposedActionStatus,
    RunState,
    StepStatus,
    ToolError,
    ToolErrorCode,
    ToolResult,
)
from yuno.executor.proposals import hold_tool_call
from yuno.orchestrator.engine import now
from yuno.settings import get_settings
from yuno.tools.context import StepContext
from yuno.tools.registry import ALWAYS_ALLOWED

POLL_SECONDS = 1.0
STEP_HEADROOM_SECONDS = 20.0  # the wait ends this long before the Step timeout, so the Agent can still finish


@dataclass
class Held:
    action_id: uuid.UUID
    refusal: ToolError | None  # None: approved, run the body


def needs_approval(agent: AgentSpec, tool: str) -> bool:
    if tool in SIDE_EFFECTING_TOOLS or tool in ALWAYS_ALLOWED:
        return False
    return any(r.tool == tool and not r.autonomous for r in agent.interaction_rules)


def wait_seconds(ctx: StepContext) -> float:
    s = get_settings()
    step_timeout = min(ctx.limits.effective("step_timeout_seconds"), s.ceiling_step_timeout_seconds)
    return max(1.0, min(s.interaction_approval_wait_seconds, step_timeout - STEP_HEADROOM_SECONDS))


async def hold_if_required(ctx: StepContext, tool: str, args: dict[str, Any]) -> Held | None:
    if not needs_approval(ctx.agent, tool):
        return None
    limit = wait_seconds(ctx)
    action = await hold_tool_call(ctx.run_id, ctx.step_id, tool, args, limit)
    started = time.monotonic()
    try:
        return Held(action.id, await _decision(ctx, action.id, limit, started))
    finally:
        await _add_wait(ctx.run_id, time.monotonic() - started)


async def _decision(ctx: StepContext, action_id: uuid.UUID, limit: float, started: float) -> ToolError | None:
    while True:
        async with session_scope() as s:
            action = await s.get(ProposedAction, action_id)
            step = await s.get(Step, ctx.step_id)
            match action.status:
                case ProposedActionStatus.approved:
                    return None
                case ProposedActionStatus.rejected:
                    approval = (await s.execute(select(Approval).where(
                        Approval.proposed_action_id == action_id))).scalar_one_or_none()
                    reason = approval.reason if approval and approval.reason else "no reason given"
                    by = approval.decided_by if approval else "an approver"
                    return ToolError(code=ToolErrorCode.NOT_APPROVED, message=f"{by} rejected this call: {reason}")
                case ProposedActionStatus.pending if step.status == StepStatus.running:
                    pass
                # ISS-092: the worker's approval_expiry tick expires any pending action past expires_at, and it
                # could reach a held call before this loop's own deadline; the Agent was then told "this call
                # was expired" instead of why. Expiry only ever means nobody decided in time, so say that; the
                # action's expires_at also carries a grace period so the tool's own deadline normally wins.
                case ProposedActionStatus.expired:
                    return ToolError(code=ToolErrorCode.NOT_APPROVED, message=f"no decision within {limit:g} s")
                case _:  # cancelled or expired elsewhere, or the Step ended while waiting
                    return ToolError(code=ToolErrorCode.NOT_APPROVED, message=f"this call was {action.status}")
        if time.monotonic() - started >= limit:
            async with session_scope() as s:
                expired = (await s.execute(update(ProposedAction).where(
                    ProposedAction.id == action_id, ProposedAction.status == ProposedActionStatus.pending)
                    .values(status=ProposedActionStatus.expired).returning(ProposedAction.id))).first()
                if expired:
                    await emit(s, ctx.run_id, "action_expired", {"proposed_action_id": str(action_id)},
                               step_id=ctx.step_id)
            if expired:
                return ToolError(code=ToolErrorCode.NOT_APPROVED, message=f"no decision within {limit:g} s")
            continue  # decided in the last instant: read it once more
        await asyncio.sleep(POLL_SECONDS)


async def carried_out(held: Held, result: ToolResult) -> None:
    """An approved call ran: record its result on the action, like an executed side effect."""
    async with session_scope() as s:
        await s.execute(update(ProposedAction).where(
            ProposedAction.id == held.action_id, ProposedAction.status == ProposedActionStatus.approved)
            .values(status=ProposedActionStatus.executed, executed_at=now(), execution_attempts=1,
                    result=result.model_dump(mode="json", exclude_none=True)))


async def _add_wait(run_id: uuid.UUID, seconds: float) -> None:
    async with session_scope() as s:
        run = await s.get(Run, run_id, with_for_update=True)
        state = RunState.model_validate(run.state)
        state.approval_wait_seconds += seconds
        run.state = state.model_dump(mode="json")
