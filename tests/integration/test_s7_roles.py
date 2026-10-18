"""S7: identity and roles. Only approvers decide, never on their own Run, and every decision is attributable."""

import uuid
from datetime import datetime

import httpx
from sqlalchemy import select

from tests.integration.approvals import actions, change, decide, start
from yuno.db.models import Approval
from yuno.db.session import session_scope


async def test_s7_ac1_only_approvers_can_decide(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(merchant="M-13")])
    [action] = await actions(api, run["id"])
    for decision in ("approve", "reject"):
        r = await decide(api, action["id"], decision, "I am an operator", headers={"X-User": "ana"})
        assert r.status_code == 403 and "approver" in r.json()["detail"], r.text
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "pending"
    assert (await decide(api, action["id"], "reject", "cleanup", headers={"X-User": "ben"})).status_code == 200


async def test_s7_ac2_cannot_approve_own_run(api: httpx.AsyncClient) -> None:
    both = {"X-User": "ben", "X-Roles": "operator,approver"}
    run = await start(api, [change(merchant="M-14")], headers=both)
    assert run["triggered_by"] == "ben"
    [action] = await actions(api, run["id"])
    r = await decide(api, action["id"], "approve", headers=both)
    assert r.status_code == 403 and "separation of duties" in r.json()["detail"], r.text
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "pending"
    other = await decide(api, action["id"], "reject", "someone else decides", headers={"X-User": "admin"})
    assert other.status_code == 200, other.text


async def test_s7_ac3_approval_records_who_when_and_hash(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(merchant="M-09", pct=5)])
    [action] = await actions(api, run["id"])
    before = datetime.fromisoformat((await api.get("/proposed-actions/" + action["id"])).json()["created_at"])
    r = await decide(api, action["id"], "approve", "looks right")
    assert r.status_code == 200, r.text
    approval = r.json()
    assert approval["decided_by"] == "ben" and approval["decision"] == "approve"
    assert approval["args_hash"] == action["args_hash"] and approval["reason"] == "looks right"
    assert datetime.fromisoformat(approval["created_at"]) >= before
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["approval"]["decided_by"] == "ben"
    async with session_scope() as s:
        row = (await s.execute(select(Approval).where(
            Approval.proposed_action_id == uuid.UUID(action["id"])))).scalar_one()
    assert (row.decided_by, row.args_hash) == ("ben", action["args_hash"]) and row.created_at is not None
