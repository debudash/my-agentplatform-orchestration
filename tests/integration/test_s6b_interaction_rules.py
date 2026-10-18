"""Interaction Rules (story 5, decisions C3 and A24): a non-autonomous Tool call waits inside its Step for a
human. Approved, it runs and its result reaches the Agent; rejected or undecided, the Agent gets NOT_APPROVED.

The test stack sets INTERACTION_APPROVAL_WAIT_SECONDS=20 for the tools service (compose.test.yaml).
"""

import asyncio
from typing import Any

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run

QUERY = {"tool": "query_declines", "input": {"window_minutes": 60, "group_by": "provider", "baseline_days": 7}}
BEN = {"X-User": "ben"}
CITED = {"name": "Cited", "requires_evidence": True, "fields": [
    {"name": "result", "type": "text", "description": "", "required": True, "enum_values": [], "item_type": "text"}]}


async def _start(api: httpx.AsyncClient, submit: dict[str, Any], contract: dict[str, Any] | None = None) -> str:
    name = unique("s6b-rule")
    spec: dict[str, Any] = {"name": name, "tools": ["query_declines"], "limits": {"step_timeout_seconds": 150},
                            "interaction_rules": [{"tool": "query_declines", "autonomous": False}]}
    if contract:
        spec["output_contract"] = contract
    agent = await create_agent(api, **spec)
    await set_script(f"agent:{name}", [QUERY, {"tool": "submit_handoff", "input": {"payload": submit}},
                                       {"text": "done"}])
    r = await api.post("/runs", json={"agent_id": agent["id"], "input": {}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _held_call(api: httpx.AsyncClient, run_id: str, timeout: float = 150) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        actions = (await api.get("/proposed-actions", params={"run_id": run_id, "status": "all"})).json()
        if actions:
            return actions[0]
        await asyncio.sleep(0.5)
    raise AssertionError(f"no held tool call for run {run_id}")


def _query_call(run: dict[str, Any]) -> dict[str, Any]:
    return next(c for c in run["tool_calls"] if c["tool"] == "query_declines")


async def test_s6b_interaction_rule_approved_call_runs_and_its_result_reaches_the_agent(api: httpx.AsyncClient) -> None:
    run_id = await _start(api, {"result": "seen", "evidence_ids": ["$evidence[-1]"]}, CITED)
    action = await _held_call(api, run_id)
    assert action["kind"] == "tool_call" and action["tool"] == "query_declines" and action["status"] == "pending"
    assert action["run_status"] == "running"  # the Run keeps running; only the tool call waits
    assert (await api.get(f"/runs/{run_id}")).json()["tool_calls"] == []  # nothing ran yet

    assert (await api.post(f"/proposed-actions/{action['id']}/decision", headers={"X-User": "ana"}, json={
        "decision": "approve", "args_hash": action["args_hash"]})).status_code == 403  # ana can't approve
    r = await api.post(f"/proposed-actions/{action['id']}/decision", headers=BEN,
                       json={"decision": "approve", "reason": "go", "args_hash": action["args_hash"]})
    assert r.status_code == 200, r.text

    run = await wait_for_run(api, run_id, timeout=180)
    assert run["status"] == "completed", run
    call = _query_call(run)
    assert call["ok"] is True and call["evidence_id"]
    assert run["handoffs"][0]["payload"]["evidence_ids"] == [call["evidence_id"]]
    done = (await api.get(f"/proposed-actions/{action['id']}")).json()
    assert done["status"] == "executed" and done["approval"]["decided_by"] == "ben"
    assert run["state"]["approval_wait_seconds"] > 0


async def test_s6b_interaction_rule_rejected_call_returns_not_approved(api: httpx.AsyncClient) -> None:
    run_id = await _start(api, {"result": "refused"})
    action = await _held_call(api, run_id)
    r = await api.post(f"/proposed-actions/{action['id']}/decision", headers=BEN,
                       json={"decision": "reject", "reason": "not during the incident", "args_hash": action["args_hash"]})
    assert r.status_code == 200, r.text

    run = await wait_for_run(api, run_id, timeout=180)
    assert run["status"] == "completed", run  # a refused tool call is an answer to the Agent, not a Run outcome
    call = _query_call(run)
    assert call["ok"] is False and call["error_code"] == "NOT_APPROVED"
    assert "not during the incident" in call["result"]["error"]["message"]
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "rejected"
    assert run["state"]["approval_feedback"] == []  # routing feedback is for Side-effecting Tools only


async def test_s6b_interaction_rule_undecided_call_expires_with_not_approved(api: httpx.AsyncClient) -> None:
    run_id = await _start(api, {"result": "nobody answered"})
    action = await _held_call(api, run_id)

    run = await wait_for_run(api, run_id, timeout=180)
    assert run["status"] == "completed", run
    call = _query_call(run)
    assert call["ok"] is False and call["error_code"] == "NOT_APPROVED"
    assert "no decision within" in call["result"]["error"]["message"]
    assert (await api.get(f"/proposed-actions/{action['id']}")).json()["status"] == "expired"
    assert run["state"]["approval_wait_seconds"] >= 15
    r = await api.post(f"/proposed-actions/{action['id']}/decision", headers=BEN,
                       json={"decision": "approve", "args_hash": action["args_hash"]})
    assert r.status_code == 409  # too late: the Agent already got its answer


async def test_s6b_interaction_rule_autonomous_tool_runs_without_asking(api: httpx.AsyncClient) -> None:
    name = unique("s6b-auto")
    agent = await create_agent(api, name=name, tools=["query_declines"],
                               interaction_rules=[{"tool": "query_declines", "autonomous": True}])
    await set_script(f"agent:{name}", [QUERY, {"tool": "submit_handoff", "input": {"payload": {"result": "x"}}},
                                       {"text": "done"}])
    r = await api.post("/runs", json={"agent_id": agent["id"], "input": {}})
    run = await wait_for_run(api, r.json()["id"])
    assert run["status"] == "completed" and _query_call(run)["ok"] is True
    assert run["proposed_actions"] == []
