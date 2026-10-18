"""S3 regression tests for review findings: each names its ISS ID and how it was found."""

import asyncio
import os
import uuid
from typing import Any

import httpx
from sqlalchemy import select

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import ModelCall, Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import RunStatus, StepStatus
from yuno.orchestrator import engine

GATEWAY = "http://gateway:8200"
LIVE = os.environ.get("YUNO_TEST_GATEWAY_LIVE", "http://gateway-live:8200")


def submit(result: str = "ok") -> dict[str, Any]:
    return {"tool": "submit_handoff", "input": {"payload": {"result": result}}}


async def _step_of(run_id: str) -> Step:
    async with session_scope() as s:
        return (await s.execute(select(Step).where(Step.run_id == uuid.UUID(run_id)))).scalar_one()


async def test_iss073_worker_leaves_a_step_the_watchdog_finished(api: httpx.AsyncClient) -> None:
    # ISS-073 (found by the S0 review): the worker wrote its own outcome over a Step and Run the watchdog had ended.
    name = unique("iss073")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"sleep": 30}, submit(), {"text": "done"}])
    run_id = (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
    for _ in range(240):
        step = await _step_of(run_id)
        if step.status == StepStatus.running and step.session_id:
            break
        await asyncio.sleep(0.25)
    async with session_scope() as s:  # what the watchdog does when it takes a Step over
        step = await s.get(Step, step.id, with_for_update=True)
        run = await s.get(Run, step.run_id, with_for_update=True)
        step.status, step.status_reason, step.ended_at = StepStatus.failed, "taken over in test", engine.now()
        await engine.finish_run(s, run, RunStatus.failed, "taken over in test")
    await asyncio.sleep(6)  # the worker notices within a supervise tick and stops its session
    step = await _step_of(run_id)
    run = (await api.get(f"/runs/{run_id}")).json()
    assert (step.status, step.status_reason) == ("failed", "taken over in test")
    assert (run["status"], run["status_reason"]) == ("failed", "taken over in test")
    events = [e["type"] for e in (await api.get(f"/runs/{run_id}/events")).json()]
    assert events.count("run_finished") == 1 and "step_finished" not in events


async def test_iss076_refusal_fallback_is_budget_checked(api: httpx.AsyncClient) -> None:
    # ISS-076 (found by the S0 review): the fallback call after a refusal skipped the cost check.
    # The worst case of the first (Haiku) call fits $0.05; the Sonnet fallback's worst case does not.
    name = unique("iss076")
    await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"stop_reason": "refusal", "fallback": submit()}, {"text": "done"}])
    spec = {"name": unique("iss076-wf"), "start": "a", "limits": {"max_cost_usd": 0.05},
            "nodes": [{"id": "a", "kind": "agent", "agent": name},
                      {"id": "end", "kind": "end", "end_status": "completed"}],
            "edges": [{"id": "done", "source": "a", "target": "end", "is_default": True}]}
    wf = (await api.post("/workflows", json=spec)).json()
    run = await wait_for_run(api, (await api.post("/runs", json={"workflow_id": wf["id"]})).json()["id"])
    assert (run["status"], run["status_reason"]) == ("limit_exceeded", "cost"), run
    refused = [e["data"] for e in (await api.get(f"/runs/{run['id']}/events")).json()
               if e["type"] == "budget_exceeded"]
    assert refused and refused[0]["model"] == "claude-sonnet-5-5"
    async with session_scope() as s:
        calls = (await s.execute(select(ModelCall).where(ModelCall.run_id == uuid.UUID(run["id"])))).scalars().all()
    assert not any(c.fell_back for c in calls)


async def _finished_step(api: httpx.AsyncClient, **limits: Any) -> tuple[str, str]:
    """An Agent with these limits, and a finished Step of it that direct gateway calls are attributed to."""
    name = unique("iss077")
    agent = await create_agent(api, name=name, tools=[], limits=limits)
    await set_script(f"agent:{name}", [{"text": "hello"}])
    async with session_scope() as s:
        run = await engine.create_run(s, agent_id=uuid.UUID(agent["id"]))
        await s.flush()
        step = (await s.execute(select(Step).where(Step.run_id == run.id))).scalar_one()
        step.status, run.status = StepStatus.submitted, RunStatus.completed
        return name, str(step.id)


async def _call(step_id: str, base: str = LIVE) -> httpx.Response:
    body = {"model": "claude-haiku-5-5", "max_tokens": 100, "messages": [{"role": "user", "content": "hi"}]}
    async with httpx.AsyncClient(base_url=base, timeout=30) as c:
        return await c.post("/v1/messages", json=body, headers={"x-yuno-step": step_id})


async def test_iss077_agent_model_calls_per_minute_is_enforced_in_live_mode(api: httpx.AsyncClient) -> None:
    # ISS-077 (found by the S0 review): Limits.model_calls_per_minute was stored but never checked. Decided: it
    # bounds real spend, so it applies in live mode only (gateway-live, against the Anthropic stub).
    _, step_id = await _finished_step(api, model_calls_per_minute=2)
    statuses = [(await _call(step_id)).status_code for _ in range(2)]
    third = await _call(step_id)
    assert statuses == [200, 200]
    error = third.json()["error"]
    assert third.status_code == 429 and (error["yuno_error"], error["yuno_limit"]) == ("rate_limited", "rate_limited")
    assert 0 < float(third.headers["retry-after"]) <= 60
    assert [(await _call(step_id, GATEWAY)).status_code for _ in range(3)] == [200, 200, 200]  # scripted: no limit


async def test_iss077_agent_daily_cost_is_enforced_in_live_mode(api: httpx.AsyncClient) -> None:
    # ISS-077 (found by the S0 review): Limits.daily_cost_usd was stored but never checked. Live mode only.
    _, step_id = await _finished_step(api, daily_cost_usd=0.00001)
    refused = await _call(step_id)  # the call's worst case ($0.00005) is over the Agent's daily limit
    error = refused.json()["error"]
    assert refused.status_code == 400
    assert (error["yuno_error"], error["yuno_limit"]) == ("budget_exceeded", "daily_cost")
    assert "daily" in error["message"]
    assert (await _call(step_id, GATEWAY)).status_code == 200  # scripted calls are not real spend
