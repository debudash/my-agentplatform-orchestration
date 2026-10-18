"""Proposed Actions: canonical arguments, their hash, the idempotency key, and creating the row (ADR 0005)."""

import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select

from yuno.db.events import emit
from yuno.db.models import ProposedAction
from yuno.db.session import session_scope
from yuno.domain.models import ProposedActionKind, ProposedActionStatus
from yuno.orchestrator.engine import now
from yuno.settings import get_settings

# ISS-092: past the tool's own deadline, so the expiry tick only cleans up calls whose tool server went away.
HELD_CALL_GRACE_SECONDS = 30.0


def canonical_args(args: BaseModel) -> dict[str, Any]:
    """The exact arguments an Approver sees and the executor sends: validated, typed, JSON-ready."""
    return json.loads(json.dumps(args.model_dump(mode="json"), sort_keys=True))


def args_hash(args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# ISS-034: the key was derived from the Run and the hash only, so the same proposal in a later Step (after a
# rejection loop) matched the earlier, already rejected action and was returned as if pending; the Run then
# moved on without asking anyone. The key now includes the Step: one proposal per Step per arguments. A repeat
# of a rejected proposal is refused by the guardrails (guardrails.previously_rejected).
def idempotency_key(run_id: uuid.UUID | str, step_id: uuid.UUID | str, hash_: str) -> str:
    return hashlib.sha256(f"{run_id}:{step_id}:{hash_}".encode()).hexdigest()


async def propose(run_id: uuid.UUID, step_id: uuid.UUID, tool: str, args: BaseModel,
                  evidence_ids: list[str]) -> ProposedAction:
    """Record a Proposed Action. The same arguments proposed twice in one Step return the first one."""
    canonical = canonical_args(args)
    hash_ = args_hash(canonical)
    key = idempotency_key(run_id, step_id, hash_)
    async with session_scope() as s:
        existing = (await s.execute(select(ProposedAction).where(ProposedAction.idempotency_key == key)))\
            .scalar_one_or_none()
        if existing is not None:
            return existing
        action = ProposedAction(run_id=run_id, step_id=step_id, tool=tool, args=canonical, args_hash=hash_,
                                idempotency_key=key, evidence_ids=list(evidence_ids), status=ProposedActionStatus.pending,
                                execution_attempts=0,
                                expires_at=now() + timedelta(hours=get_settings().approval_ttl_hours))
        s.add(action)
        await s.flush()
        await emit(s, run_id, "action_proposed", {"proposed_action_id": str(action.id), "tool": tool,
                                                  "args": canonical, "args_hash": hash_,
                                                  "evidence_ids": list(evidence_ids),
                                                  "expires_at": action.expires_at.isoformat()}, step_id=step_id)
        return action


async def hold_tool_call(run_id: uuid.UUID, step_id: uuid.UUID, tool: str, args: dict[str, Any],
                         wait_seconds: float) -> ProposedAction:
    """Record a non-autonomous tool call for a decision. Every call asks: the key is never reused."""
    canonical = json.loads(json.dumps(args, sort_keys=True, default=str))
    hash_ = args_hash(canonical)
    async with session_scope() as s:
        action = ProposedAction(run_id=run_id, step_id=step_id, tool=tool, kind=ProposedActionKind.tool_call,
                                args=canonical, args_hash=hash_,
                                idempotency_key=idempotency_key(run_id, step_id, f"{hash_}:{uuid.uuid4()}"),
                                evidence_ids=[], status=ProposedActionStatus.pending, execution_attempts=0,
                                expires_at=now() + timedelta(seconds=wait_seconds + HELD_CALL_GRACE_SECONDS))
        s.add(action)
        await s.flush()
        await emit(s, run_id, "action_proposed", {"proposed_action_id": str(action.id), "tool": tool,
                                                  "kind": ProposedActionKind.tool_call.value, "args": canonical,
                                                  "args_hash": hash_, "evidence_ids": [],
                                                  "expires_at": action.expires_at.isoformat()}, step_id=step_id)
        return action
