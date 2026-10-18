"""The executor: carries out approved Proposed Actions with their idempotency key, expires stale ones, and
resumes Runs once every action of the awaiting Step is decided. The model is never involved (ADR 0005)."""

import asyncio
import hashlib
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select, text, update

from yuno.db.events import emit
from yuno.db.models import Approval, Artifact, ProposedAction, Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import (
    RESOLVED_ACTION_STATUSES,
    ArtifactReceipt,
    ArtifactRelease,
    ArtifactStatus,
    ProposedActionKind,
    RoutingChange,
    RoutingChangeReceipt,
    RunStatus,
)
from yuno.domain.models import ProposedActionStatus as Status
from yuno.executor.proposals import args_hash
from yuno.observability import tracing
from yuno.observability.logging import get_logger, log_fields, run_id_var, step_id_var
from yuno.observability.tracing import headers_for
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
    url = get_settings().routing_url
    # S12: the Run's trace context and IDs, so routing's records and log lines join the Run.
    headers = headers_for(url, {"Idempotency-Key": key, "X-Yuno-Run": run_id_var.get() or "",
                                "X-Yuno-Step": step_id_var.get() or ""})
    try:
        async with httpx.AsyncClient(base_url=url, timeout=10.0) as client:
            r = await client.post("/routes/changes", json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise Transient(type(exc).__name__) from exc
    if r.status_code >= 500 or r.status_code == 429:
        raise Transient(f"routing answered {r.status_code}")
    if r.status_code >= 400:
        raise Permanent(f"routing refused ({r.status_code}): {r.text[:300]}")
    receipt = RoutingChangeReceipt.model_validate(r.json())
    return {"change_id": receipt.id, "replayed": receipt.replayed, "receipt": receipt.model_dump(mode="json")}


def _write_release(folder: Path, name: str, content: bytes, digest: str) -> bool:
    """Write the file and its .sha256 next to it. False when exactly this content is already there (a replay)."""
    target = folder / name
    if target.is_file():
        if hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            return False
        raise Permanent(f"a different {name} was already released for this Run")
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / f".{name}.partial"
    partial.write_bytes(content)
    partial.replace(target)  # atomic: a reader sees the whole file or none
    (folder / f"{name}.sha256").write_text(f"{digest}  {name}\n", encoding="utf-8")
    return True


async def _release_artifact(args: dict[str, Any], key: str) -> dict[str, Any]:
    """S11-AC3: copy exactly the approved artifact out of the store as a file. It is written, never executed."""
    release = ArtifactRelease.model_validate(args)
    async with session_scope() as s:
        artifact = await s.get(Artifact, release.artifact_id)
        if artifact is None:
            raise Permanent(f"artifact {release.artifact_id} does not exist")
        content, run_id = artifact.content.encode("utf-8"), artifact.run_id
    digest = hashlib.sha256(content).hexdigest()
    if digest != release.sha256 or artifact.name != release.name:  # the approval covers these bytes only
        raise Permanent("the stored artifact differs from the one approved")
    folder = Path(get_settings().released_dir) / str(run_id)
    try:
        written = await asyncio.to_thread(_write_release, folder, release.name, content, digest)
    except OSError as exc:  # a full or unmounted volume may recover; the same key retries
        raise Transient(f"release directory: {exc}") from exc
    path = str(folder / release.name)
    async with session_scope() as s:
        row = await s.get(Artifact, release.artifact_id, with_for_update=True)
        replayed = not written or row.status == ArtifactStatus.released
        if row.status != ArtifactStatus.released:
            row.status, row.released_path, row.released_at = ArtifactStatus.released, path, engine.now()
            row.released_by_action = (await s.execute(select(ProposedAction.id).where(
                ProposedAction.idempotency_key == key))).scalar_one_or_none()
    receipt = ArtifactReceipt(artifact_id=release.artifact_id, path=path, sha256=digest, size=len(content),
                              replayed=replayed)
    return receipt.model_dump(mode="json")


# The target system for each Side-effecting Tool: stored arguments + idempotency key -> result.
Target = Callable[[dict[str, Any], str], Awaitable[dict[str, Any]]]
TARGETS: dict[str, Target] = {"propose_routing_change": _call_routing, "release_artifact": _release_artifact}


def target_for(tool: str) -> Target:
    if tool not in TARGETS:
        raise Permanent(f"no executor target for tool {tool!r}")
    return TARGETS[tool]



# ISS-032: an executor whose lease lapsed mid-call kept going and overwrote the status and result written by the
# executor that re-claimed the action (a late "failed" or "approved" could even undo "executed"). Each claim now
# carries a fresh token: the holder renews its lease while the call is in flight, and every write after the
# call is conditional on still holding that token, so a stale executor's writes change nothing.
@dataclass(frozen=True)
class Claim:
    action_id: uuid.UUID
    token: uuid.UUID


async def claim() -> Claim | None:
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
            WHERE pa.kind = 'side_effect'
              AND (pa.status = 'approved' OR (pa.status = 'executing' AND pa.lease_until < now()))
            ORDER BY pa.created_at FOR UPDATE OF pa SKIP LOCKED LIMIT 1"""))).first()
        if row is None:
            return None
        action = await s.get(ProposedAction, row[0])
        action.status = Status.executing
        action.execution_attempts += 1
        action.lease_until = engine.now() + lease
        action.claim_token = uuid.uuid4()
        return Claim(action.id, action.claim_token)


def _held(c: Claim):  # noqa: ANN202
    return (ProposedAction.id == c.action_id, ProposedAction.status == Status.executing,
            ProposedAction.claim_token == c.token)


async def _renew(c: Claim) -> None:
    """Keep the lease while the target call is in flight."""
    lease = get_settings().executor_lease_seconds
    while True:
        await asyncio.sleep(lease / 3)
        async with session_scope() as s:
            await s.execute(update(ProposedAction).where(*_held(c))
                            .values(lease_until=engine.now() + timedelta(seconds=lease)))


async def execute(c: Claim) -> None:
    async with session_scope() as s:
        action = (await s.execute(select(ProposedAction).where(*_held(c)))).scalar_one_or_none()
        if action is None:
            log.warning("claim lost before executing", extra=log_fields(proposed_action_id=str(c.action_id)))
            return
        approval = (await s.execute(select(Approval).where(Approval.proposed_action_id == c.action_id))).scalar_one()
        args, key, run_id, attempts, tool = dict(action.args), action.idempotency_key, action.run_id, \
            action.execution_attempts, action.tool
        step_id, trace_id = action.step_id, (await s.get(Run, run_id)).trace_id
    if args_hash(args) != approval.args_hash:  # what runs must be exactly what was approved
        await _finish(c, run_id, Status.failed, {"error": "arguments differ from the approved hash"}, "action_failed")
        return
    renewal = asyncio.create_task(_renew(c))
    try:
        # S12: the target call (routing) carries the Run's trace, under the Step that proposed the action.
        tokens = run_id_var.set(str(run_id)), step_id_var.set(str(step_id))
        try:
            with tracing.child_of_step(f"execute {tool}", trace_id, step_id, run_id):
                outcome = await _attempt(tool, args, key)
        finally:
            run_id_var.reset(tokens[0])
            step_id_var.reset(tokens[1])
    finally:
        renewal.cancel()
    if outcome is not None:
        await _finish(c, run_id, *outcome)
        return
    if attempts >= get_settings().executor_max_attempts:
        await _finish(c, run_id, Status.failed, {"error": f"gave up after {attempts} attempts"}, "action_failed")
        return
    async with session_scope() as s:  # the same key is reused next time, so a retry can never apply twice
        released = (await s.execute(update(ProposedAction).where(*_held(c))
                                    .values(status=Status.approved, lease_until=None, claim_token=None)
                                    .returning(ProposedAction.id))).first()
        if released:
            log.warning("target unavailable, will retry", extra=log_fields(proposed_action_id=str(c.action_id)))
            await emit(s, run_id, "action_retry", {"proposed_action_id": str(c.action_id), "attempts": attempts})


async def _attempt(tool: str, args: dict[str, Any], key: str) -> tuple[Status, dict[str, Any], str] | None:
    """Call the target, retrying transient errors with backoff. None means 'still unavailable, try later'."""
    for delay in (*BACKOFF, None):
        try:
            return Status.executed, await target_for(tool)(args, key), "action_executed"
        except Transient as exc:
            log.info("transient target error", extra=log_fields(error=str(exc)))
            if delay is None:
                return None
            await asyncio.sleep(delay)
        except Permanent as exc:
            return Status.failed, {"error": str(exc)}, "action_failed"
    return None


async def _finish(c: Claim, run_id: uuid.UUID, status: Status, result: dict[str, Any], event: str) -> None:
    async with session_scope() as s:
        done = (await s.execute(update(ProposedAction).where(*_held(c)).values(
            status=status, result=result, lease_until=None, claim_token=None,
            executed_at=engine.now() if status == Status.executed else None)
            .returning(ProposedAction.step_id, ProposedAction.execution_attempts))).first()
        if done is None:  # another executor holds the claim now; its outcome stands
            log.warning("claim lost; outcome dropped", extra=log_fields(proposed_action_id=str(c.action_id),
                                                                        status=status.value))
            return
        await emit(s, run_id, event, {"proposed_action_id": str(c.action_id), "attempts": done[1], **result},
                   step_id=done[0])


async def execute_approved(limit: int = 10) -> None:
    """Executor tick: carry out approved actions, then resume Runs whose actions are all decided."""
    for _ in range(limit):
        held = await claim()
        if held is None:
            break
        await execute(held)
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
            actions = (await s.execute(select(ProposedAction).where(
                ProposedAction.step_id == step.id, ProposedAction.kind == ProposedActionKind.side_effect))).scalars().all()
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
