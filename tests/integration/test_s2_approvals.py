"""S2: the approval gate and idempotent execution. Agents propose; the platform executes after an Approval."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx

from tests.conftest import wait_for_run
from tests.integration.approvals import (
    EVIDENCE,
    ROUTING,
    actions,
    change,
    decide,
    routing_changes,
    set_action,
    start,
    wait_action,
)
from yuno.executor.runner import execute_approved


async def test_s2_ac1_proposal_awaits_approval_without_calling_routing(api: httpx.AsyncClient) -> None:
    run = await start(api, [change()])
    assert run["status"] == "awaiting_approval", run
    [action] = await actions(api, run["id"])
    assert action["status"] == "pending"
    assert action["args"] == {"merchant": "M-01", "from_provider": "PRV_B", "to_provider": "PRV_A", "pct": 20.0,
                              "reason": "PRV_B decline spike"}
    assert action["evidence_ids"] == [EVIDENCE]
    call = next(c for c in run["tool_calls"] if c["tool"] == "propose_routing_change")
    assert call["ok"] and call["result"]["data"] == {"status": "pending_approval",
                                                     "proposed_action_id": action["id"]}
    events = [e["type"] for e in (await api.get(f"/runs/{run['id']}/events")).json()]
    assert "action_proposed" in events and "awaiting_approval" in events
    assert await routing_changes(action["idempotency_key"]) == []


async def test_s2_ac2_approval_executes_exactly_the_stored_arguments(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(merchant="M-02", pct=15)])
    [action] = await actions(api, run["id"])
    r = await decide(api, action["id"], "approve", "spike confirmed")
    assert r.status_code == 200, r.text

    done = await wait_for_run(api, run["id"])
    assert done["status"] == "completed", done
    executed = await wait_action(api, action["id"], {"executed"})
    [routed] = await routing_changes(action["idempotency_key"])
    assert (routed["merchant"], routed["from_provider"], routed["to_provider"], routed["pct"]) == \
        ("M-02", "PRV_B", "PRV_A", 15.0)
    assert routed["idempotency_key"] == action["idempotency_key"]
    assert executed["result"]["change_id"] == routed["id"]
    events = [e["type"] for e in (await api.get(f"/runs/{run['id']}/events")).json()]
    assert events.index("action_approved") < events.index("action_executed") < events.index("run_finished")


async def test_s2_ac3_unapproved_action_never_reaches_routing(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(merchant="M-03")])
    [action] = await actions(api, run["id"])
    await asyncio.sleep(3)  # several executor ticks
    await execute_approved()
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "pending"
    assert await routing_changes(action["idempotency_key"]) == []

    # Even marked approved by hand, with no Approval row the executor will not carry it out.
    await set_action(action["id"], status="approved")
    await execute_approved()
    await asyncio.sleep(2)
    assert await routing_changes(action["idempotency_key"]) == []
    await set_action(action["id"], status="expired")


async def test_s2_ac4_double_approve_retry_and_replay_change_routing_once(api: httpx.AsyncClient) -> None:
    # A second, undecided action keeps the Run awaiting approval, where the executor may still act.
    run = await start(api, [change(merchant="M-04", pct=10), change(merchant="M-10", pct=5)])
    action, sibling = sorted(await actions(api, run["id"]), key=lambda a: a["args"]["merchant"])
    first, second = await asyncio.gather(decide(api, action["id"], "approve"), decide(api, action["id"], "approve"))
    assert sorted([first.status_code, second.status_code]) == [200, 409], (first.text, second.text)
    executed = await wait_action(api, action["id"], {"executed"})

    # The executor retries (as after a crash between the call and recording it): same key, one change.
    await set_action(action["id"], status="approved")
    await execute_approved()
    await set_action(action["id"], status="approved")
    await execute_approved()
    again = await wait_action(api, action["id"], {"executed"})
    assert again["result"]["change_id"] == executed["result"]["change_id"]

    # A replayed request with the same key returns the original change; a different body is refused.
    body = {k: action["args"][k] for k in ("merchant", "from_provider", "to_provider", "pct", "reason")}
    async with httpx.AsyncClient(base_url=ROUTING, timeout=10) as c:
        replay = await c.post("/routes/changes", json=body, headers={"Idempotency-Key": action["idempotency_key"]})
        assert replay.status_code == 200 and replay.json()["id"] == executed["result"]["change_id"]
        clash = await c.post("/routes/changes", json={**body, "pct": 11},
                             headers={"Idempotency-Key": action["idempotency_key"]})
        assert clash.status_code == 422
    assert len(await routing_changes(action["idempotency_key"])) == 1
    assert (await decide(api, sibling["id"], "reject", "test cleanup")).status_code == 200


async def test_s2_ac5_rejection_records_reason_and_follows_rejection_edge(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(merchant="M-05")])
    [action] = await actions(api, run["id"])
    r = await decide(api, action["id"], "reject", "PRV_A is at capacity this week")
    assert r.status_code == 200, r.text

    done = await wait_for_run(api, run["id"])
    assert done["status"] == "rejected", done
    assert "PRV_A is at capacity this week" in done["state"]["approval_feedback"]
    routed = [e["data"] for e in (await api.get(f"/runs/{run['id']}/events")).json() if e["type"] == "routed"]
    assert routed[-1]["edge"] == "on_reject" and routed[-1]["to"] == "declined"
    await asyncio.sleep(2)
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "rejected"
    assert await routing_changes(action["idempotency_key"]) == []


async def test_s2_ac6_expired_action_ends_run_and_never_executes(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(merchant="M-06")])
    [action] = await actions(api, run["id"])
    await set_action(action["id"], expires_at=datetime.now(UTC) - timedelta(minutes=1))

    done = await wait_for_run(api, run["id"], timeout=30)
    assert done["status"] == "approval_expired", done
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "expired"
    late = await decide(api, action["id"], "approve")
    assert late.status_code == 409, late.text
    await execute_approved()
    assert await routing_changes(action["idempotency_key"]) == []


async def test_s2_ac7_out_of_policy_proposals_are_refused(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(pct=80), change(to_provider="PRV_X"), change(evidence=[]),
                            change(evidence=["q-deadbeef"]), change(to_provider="PRV_B")])
    assert run["status"] == "completed", run  # nothing pending, so nothing to wait for
    calls = [c for c in run["tool_calls"] if c["tool"] == "propose_routing_change"]
    assert len(calls) == 5
    assert all(c["error_code"] == "BLOCKED_BY_GUARDRAIL" for c in calls), calls
    assert await actions(api, run["id"]) == []
    blocked = [e for e in (await api.get(f"/runs/{run['id']}/events")).json() if e["type"] == "guardrail_blocked"]
    assert len(blocked) == 5


async def test_s2_ac7_sixth_merchant_in_a_run_is_refused(api: httpx.AsyncClient) -> None:
    merchants = [f"M-{i:02d}" for i in range(7, 13)]
    run = await start(api, [change(merchant=m, pct=5) for m in merchants])
    assert run["status"] == "awaiting_approval", run
    created = await actions(api, run["id"])
    assert sorted(a["args"]["merchant"] for a in created) == merchants[:5]
    last = [c for c in run["tool_calls"] if c["tool"] == "propose_routing_change"][-1]
    assert last["error_code"] == "BLOCKED_BY_GUARDRAIL" and last["args"]["merchant"] == "M-12"
    for a in created:  # clean up: nothing left for an approver
        assert (await decide(api, a["id"], "reject", "test cleanup")).status_code == 200
