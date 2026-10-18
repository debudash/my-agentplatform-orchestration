"""Regression tests for the S2 review findings (ISS-030 onwards). Found by: S2+S7 /code-review."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import httpx

from tests.integration.approvals import (
    ROUTING,
    actions,
    approval_row,
    change,
    decide,
    routing_changes,
    set_action,
    start,
    wait_action,
)
from yuno.db.models import ProposedAction, Run
from yuno.db.session import session_scope
from yuno.domain.models import RunStatus
from yuno.executor.runner import claim, execute, execute_approved
from yuno.orchestrator import engine


async def test_iss030_approved_then_cancelled_never_executes(api: httpx.AsyncClient) -> None:
    """ISS-030: an action approved just before its Run was cancelled was still carried out."""
    run = await start(api, [change(merchant="M-01", pct=3)])
    [action] = await actions(api, run["id"])
    async with session_scope() as s:  # approved, then cancelled, before any executor tick could see it
        s.add(approval_row(action))
        await set_status(s, action["id"], "approved")
        await engine.request_cancel(s, uuid.UUID(run["id"]), "ana")
    await execute_approved()
    await asyncio.sleep(2)
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "cancelled"
    assert await routing_changes(action["idempotency_key"]) == []

    # Even marked approved again by hand, an action of a finished Run is never claimed.
    await set_action(action["id"], status="approved")
    await execute_approved()
    await asyncio.sleep(2)
    assert await routing_changes(action["idempotency_key"]) == []
    await set_action(action["id"], status="cancelled")


async def test_iss030_sibling_expiry_stops_an_approved_action(api: httpx.AsyncClient) -> None:
    """ISS-030: when one action expired, its approved sibling still ran after the Run had ended."""
    run = await start(api, [change(merchant="M-02", pct=3), change(merchant="M-05", pct=3)])
    approved, expiring = sorted(await actions(api, run["id"]), key=lambda a: a["args"]["merchant"])
    async with session_scope() as s:  # the expiry tick's work, in the same transaction as the approval
        s.add(approval_row(approved))
        await set_status(s, approved["id"], "approved")
        await set_status(s, expiring["id"], "expired")
        r = await s.get(Run, uuid.UUID(run["id"]), with_for_update=True)
        await engine.finish_run(s, r, RunStatus.approval_expired, "a Proposed Action expired")
    await execute_approved()
    await asyncio.sleep(2)
    assert (await api.get(f"/proposed-actions/{approved['id']}")).json()["status"] == "expired"
    assert await routing_changes(approved["idempotency_key"]) == []


async def test_s2_ac4_iss031_concurrent_duplicate_key_returns_the_original(api: httpx.AsyncClient) -> None:
    """ISS-031: a duplicate request in flight with the same key got 422 (split drained) instead of the original."""
    key = uuid.uuid4().hex
    async with httpx.AsyncClient(base_url=ROUTING, timeout=10) as c:
        share = next(r["pct"] for r in (await c.get("/routes/M-08")).json() if r["provider"] == "PRV_B")
        body = {"merchant": "M-08", "from_provider": "PRV_B", "to_provider": "PRV_D", "pct": share, "reason": "drain"}
        replies = await asyncio.gather(*(c.post("/routes/changes", json=body, headers={"Idempotency-Key": key})
                                         for _ in range(4)))
    assert sorted(r.status_code for r in replies) == [200, 200, 200, 201], [r.text for r in replies]
    assert len({r.json()["id"] for r in replies}) == 1
    assert len(await routing_changes(key)) == 1


async def test_s2_ac4_iss032_stale_executor_cannot_overwrite_the_claim_holder(api: httpx.AsyncClient) -> None:
    """ISS-032: an executor whose lease lapsed kept going and overwrote the result of the one that re-claimed."""
    run = await start(api, [change(merchant="M-12", pct=3), change(merchant="M-13", pct=3)])
    action, sibling = sorted(await actions(api, run["id"]), key=lambda a: a["args"]["merchant"])
    async with session_scope() as s:
        s.add(approval_row(action))
        await set_status(s, action["id"], "approved")
    stale = None
    for _ in range(5):  # take the claim before the worker's tick does
        stale = await claim()
        if stale is not None:
            break
        await set_action(action["id"], status="approved")
    assert stale is not None
    await set_action(action["id"], lease_until=datetime.now(UTC) - timedelta(seconds=1))  # the lease lapses

    await execute_approved()  # a second executor re-claims and carries it out
    first = await wait_action(api, action["id"], {"executed"})
    await asyncio.gather(execute(stale), execute_approved())  # the stale one wakes up next to another tick
    final = (await api.get(f"/proposed-actions/{action['id']}")).json()
    assert final["status"] == "executed" and final["result"] == first["result"]
    assert len(await routing_changes(action["idempotency_key"])) == 1
    await decide(api, sibling["id"], "reject", "test cleanup")


async def set_status(s, action_id: str, status: str) -> None:  # noqa: ANN001
    action = await s.get(ProposedAction, uuid.UUID(action_id))
    action.status = status
    await s.flush()

