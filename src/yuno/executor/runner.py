"""The executor: carries out approved Proposed Actions with their idempotency key, expires stale ones, and
resumes Runs once every action of the awaiting Step is decided. The model is never involved (ADR 0005)."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select, text, update

from yuno.db.events import emit
from yuno.db.models import Approval, ProposedAction, Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import RESOLVED_ACTION_STATUSES, RoutingChange, RoutingChangeReceipt, RunStatus
from yuno.domain.models import ProposedActionStatus as Status
from yuno.executor.proposals import args_hash
from yuno.observability.logging import get_logger, log_fields
from yuno.orchestrator import engine
from yuno.settings import get_settings

log = get_logger("yuno.executor")
BACKOFF = (0.5, 1.0, 2.0)


class Transient(Exception):
    """The target system may succeed if asked again with the same key."""


class Permanent(Exception):
    """The target system refused the request; asking again will not help."""


async def _call_routing(args: dict[str, Any], key: str) -> dict[str, Any]:
    body = RoutingChange.model_validate(args).model_dump(mode="json")
    try:
        async with httpx.AsyncClient(base_url=get_settings().routing_url, timeout=10.0) as client:
            r = await client.post("/routes/changes", json=body, headers={"Idempotency-Key": key})
    except httpx.HTTPError as exc:
        raise Transient(type(exc).__name__) from exc
    if r.status_code >= 500 or r.status_code == 429:
        raise Transient(f"routing answered {r.status_code}")
    if r.status_code >= 400:
        raise Permanent(f"routing refused ({r.status_code}): {r.text[:300]}")
    receipt = RoutingChangeReceipt.model_validate(r.json())
    return {"change_id": receipt.id, "replayed": receipt.replayed, "receipt": receipt.model_dump(mode="json")}


# The target system for each Side-effecting Tool: stored arguments + idempotency key -> result.
Target = Callable[[dict[str, Any], str], Awaitable[dict[str, Any]]]
TARGETS: dict[str, Target] = {"propose_routing_change": _call_routing}


def target_for(tool: str) -> Target:
    if tool not in TARGETS:
        raise Permanent(f"no executor target for tool {tool!r}")
    return TARGETS[tool]


async def claim() -> uuid.UUID | None:
    """One approved action with a matching Approval, or one whose executing claim lapsed (a crashed worker).

    Only actions of Runs in awaiting_approval qualify (ISS-030): a Run leaves that status either by resuming,
    which waits until every action is resolved, or by finishing, which resolves the open ones.
    """
    lease = timedelta(seconds=get_settings().executor_lease_seconds)
    async with session_scope() as s:
        row = (await s.execute(text("""
            SELECT pa.id FROM proposed_actions pa
            JOIN approvals a ON a.proposed_action_id = pa.id AND a.decision = 'approve' AND a.args_hash = pa.args_hash
            JOIN runs r ON r.id = pa.run_id AND r.status = 'awaiting_approval'
            WHERE pa.status = 'approved' OR (pa.status = 'executing' AND pa.lease_until < now())
            ORDER BY pa.created_at FOR UPDATE OF pa SKIP LOCKED LIMIT 1"""))).first()
        if row is None:
            return None
        action = await s.get(ProposedAction, row[0])
        action.status = Status.executing
        action.execution_attempts += 1
        action.lease_until = engine.now() + lease
        return action.id


async def execute(action_id: uuid.UUID) -> None:
    async with session_scope() as s:
        action = await s.get(ProposedAction, action_id)
        approval = (await s.execute(select(Approval).where(Approval.proposed_action_id == action_id))).scalar_one()
        args, key, run_id, attempts, tool = dict(action.args), action.idempotency_key, action.run_id, \
            action.execution_attempts, action.tool
    if args_hash(args) != approval.args_hash:  # what runs must be exactly what was approved
        await _finish(action_id, run_id, Status.failed, {"error": "arguments differ from the approved hash"},
                      "action_failed")
        return
    error: str | None = None
    for delay in (*BACKOFF, None):
        try:
            result = await target_for(tool)(args, key)
        except Transient as exc:
            error = str(exc)
            if delay is not None:
                await asyncio.sleep(delay)
                continue
            break
        except Permanent as exc:
            await _finish(action_id, run_id, Status.failed, {"error": str(exc)}, "action_failed")
            return
        await _finish(action_id, run_id, Status.executed, result, "action_executed")
        return
    if attempts >= get_settings().executor_max_attempts:
        await _finish(action_id, run_id, Status.failed, {"error": f"gave up after {attempts} attempts: {error}"},
                      "action_failed")
        return
    log.warning("target unavailable, will retry", extra=log_fields(proposed_action_id=str(action_id), error=error))
    async with session_scope() as s:  # the same key is reused next time, so a retry can never apply twice
        await s.execute(update(ProposedAction).where(ProposedAction.id == action_id)
                        .values(status=Status.approved, lease_until=None))
        await emit(s, run_id, "action_retry", {"proposed_action_id": str(action_id), "attempts": attempts,
                                               "error": error})


async def _finish(action_id: uuid.UUID, run_id: uuid.UUID, status: Status, result: dict[str, Any],
                  event: str) -> None:
    async with session_scope() as s:
        action = await s.get(ProposedAction, action_id, with_for_update=True)
        action.status = status
        action.result = result
        action.lease_until = None
        if status == Status.executed:
            action.executed_at = engine.now()
        await emit(s, run_id, event, {"proposed_action_id": str(action_id), "attempts": action.execution_attempts,
                                      **result}, step_id=action.step_id)


async def execute_approved(limit: int = 10) -> None:
    """Executor tick: carry out approved actions, then resume Runs whose actions are all decided."""
    for _ in range(limit):
        action_id = await claim()
        if action_id is None:
            break
        await execute(action_id)
    await resume_decided()


async def resume_decided() -> None:
    async with session_scope() as s:
        runs = (await s.execute(select(Run.id).where(Run.status == RunStatus.awaiting_approval))).scalars().all()
    for run_id in runs:
        async with session_scope() as s:
            run = await s.get(Run, run_id, with_for_update=True)
            if run.status != RunStatus.awaiting_approval:
                continue
            step = (await s.execute(select(Step).where(Step.run_id == run_id).order_by(Step.seq.desc())
                                    .limit(1))).scalar_one()
            actions = (await s.execute(select(ProposedAction).where(ProposedAction.step_id == step.id))).scalars().all()
            if not actions or any(a.status not in RESOLVED_ACTION_STATUSES for a in actions):
                continue
            await engine.resume_after_decisions(s, run, step, list(actions))


async def expire_pending() -> None:
    """Expiry tick: a pending action past its expiry never runs, and its Run ends as approval_expired."""
    async with session_scope() as s:
        expired = (await s.execute(
            update(ProposedAction).where(ProposedAction.status == Status.pending,
                                         ProposedAction.expires_at < engine.now())
            .values(status=Status.expired).returning(ProposedAction.id, ProposedAction.run_id, ProposedAction.step_id)
        )).all()
        for action_id, run_id, step_id in expired:
            await emit(s, run_id, "action_expired", {"proposed_action_id": str(action_id)}, step_id=step_id)
        for run_id in {r for _, r, _ in expired}:
            run = await s.get(Run, run_id, with_for_update=True)
            if run.status == RunStatus.awaiting_approval:  # finish_run expires the siblings, approved ones too
                await engine.finish_run(s, run, RunStatus.approval_expired, "a Proposed Action expired")
