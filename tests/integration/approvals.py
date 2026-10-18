"""Helpers shared by the S2 and S7 tests: a scripted Operator Workflow, proposals and the routing service."""

import os
import uuid
from typing import Any

import httpx
from sqlalchemy import update

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import ProposedAction
from yuno.db.session import session_scope
from yuno.domain.models import BUILTIN_CONTRACTS
from yuno.tools.payments import evidence_id

ROUTING = os.environ.get("YUNO_TEST_ROUTING", "http://routing:8300")
STATS = {"observed_declined": 32, "observed_total": 100, "baseline_rate": 0.05}
# compute_stats' evidence ID is a hash of its arguments, so a script can cite it before the tool runs.
EVIDENCE = evidence_id("c", {"args": STATS})
BEN = {"X-User": "ben"}


def change(merchant: str = "M-01", from_provider: str = "PRV_B", to_provider: str = "PRV_A", pct: float = 20,
           evidence: list[str] | None = None, reason: str = "PRV_B decline spike") -> dict[str, Any]:
    return {"merchant": merchant, "from_provider": from_provider, "to_provider": to_provider, "pct": pct,
            "reason": reason, "evidence_ids": [EVIDENCE] if evidence is None else evidence}


async def operator_workflow(api: httpx.AsyncClient, proposals: list[dict[str, Any]]) -> str:
    """An Operator Agent scripted to gather evidence and make `proposals`, in a Workflow whose rejection
    edge (approval == rejected) leads to a `rejected` end node."""
    name = unique("s2-operator")
    await create_agent(api, name=name, tools=["compute_stats", "propose_routing_change"],
                       output_contract=BUILTIN_CONTRACTS["ActionProposal"].model_dump(mode="json"))
    turns: list[dict[str, Any]] = [{"tool": "compute_stats", "input": STATS}]
    turns += [{"tool": "propose_routing_change", "input": p} for p in proposals]
    turns += [{"tool": "submit_handoff", "input": {"payload": {
        "proposed": True, "summary": "moved traffic off PRV_B", "rationale": f"spike, see {EVIDENCE}",
        "evidence_ids": [EVIDENCE]}}}, {"text": "done"}]
    await set_script(f"agent:{name}", turns)
    spec = {"name": unique("s2-wf"), "start": "operator", "nodes": [
        {"id": "operator", "kind": "agent", "agent": name},
        {"id": "done", "kind": "end", "end_status": "completed"},
        {"id": "declined", "kind": "end", "end_status": "rejected"}], "edges": [
        {"id": "on_reject", "source": "operator", "target": "declined", "label": "approval rejected",
         "condition": {"predicates": [{"field": "approval", "op": "==", "value": "rejected"}]}},
        {"id": "finish", "source": "operator", "target": "done", "is_default": True}]}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def start(api: httpx.AsyncClient, proposals: list[dict[str, Any]], headers: dict[str, str] | None = None,
                wait_for: set[str] | None = None) -> dict[str, Any]:
    wf = await operator_workflow(api, proposals)
    r = await api.post("/runs", json={"workflow_id": wf, "input": {"question": "PRV_B spike?"}}, headers=headers)
    assert r.status_code == 201, r.text
    return await wait_for_run(api, r.json()["id"], statuses=wait_for or {"awaiting_approval", "completed",
                                                                          "failed", "rejected"})


async def actions(api: httpx.AsyncClient, run_id: str) -> list[dict[str, Any]]:
    r = await api.get("/proposed-actions", params={"run_id": run_id, "status": "all"})
    assert r.status_code == 200, r.text
    return r.json()


async def decide(api: httpx.AsyncClient, action_id: str, decision: str, reason: str = "",
                 headers: dict[str, str] | None = None) -> httpx.Response:
    shown = (await api.get(f"/proposed-actions/{action_id}")).json()["args_hash"]
    return await api.post(f"/proposed-actions/{action_id}/decision",
                          json={"decision": decision, "reason": reason, "args_hash": shown},
                          headers=headers if headers is not None else BEN)


async def routing_changes(key: str) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(base_url=ROUTING, timeout=10) as c:
        r = await c.get("/routes/changes", params={"idempotency_key": key})
        r.raise_for_status()
        return r.json()


async def set_action(action_id: str, **values: Any) -> None:
    async with session_scope() as s:
        await s.execute(update(ProposedAction).where(ProposedAction.id == uuid.UUID(action_id)).values(**values))


async def wait_action(api: httpx.AsyncClient, action_id: str, statuses: set[str], timeout: float = 30.0) -> dict:
    import asyncio

    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        a = (await api.get(f"/proposed-actions/{action_id}")).json()
        if a["status"] in statuses:
            return a
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"action {action_id} still {a['status']}")
        await asyncio.sleep(0.5)


def approval_row(action: dict[str, Any], by: str = "ben") -> Any:
    """An Approval written straight to the database, so a test controls exactly when it becomes visible."""
    from yuno.db.models import Approval

    return Approval(proposed_action_id=uuid.UUID(action["id"]), decision="approve", decided_by=by, reason="",
                    args_hash=action["args_hash"])
