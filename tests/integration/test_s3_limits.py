"""S3: termination and resilience. Every limit ends the Run with its `limit_exceeded` reason, the lowest limit
wins, cancel stops within one tool call, the watchdog ends Runs whose worker died, and failures are retried."""

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select, update

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import ModelCall, Step, Workflow, WorkflowVersion
from yuno.db.session import session_scope
from yuno.domain.models import RunStatus, StepStatus
from yuno.orchestrator import engine

QUERY = {"tool": "query_declines", "input": {"window_minutes": 60, "group_by": "provider"}}
OPENCODE = "http://opencode:4096"


def submit(result: str = "ok") -> dict[str, Any]:
    return {"tool": "submit_handoff", "input": {"payload": {"result": result}}}


def finish(*turns: dict[str, Any]) -> list[dict[str, Any]]:
    return [*turns, submit(), {"text": "done"}]


async def agent_with(api: httpx.AsyncClient, turns: list[dict[str, Any]], **spec: Any) -> dict[str, Any]:
    name = unique("s3")
    agent = await create_agent(api, name=name, tools=spec.pop("tools", ["query_declines"]), **spec)
    await set_script(f"agent:{name}", turns)
    return agent


async def run_agent(api: httpx.AsyncClient, agent: dict[str, Any], timeout: float = 120) -> dict[str, Any]:
    r = await api.post("/runs", json={"agent_id": agent["id"]})
    assert r.status_code == 201, r.text
    return await wait_for_run(api, r.json()["id"], timeout=timeout)


def one_node(agent: str, **limits: Any) -> dict[str, Any]:
    return {"name": unique("s3-wf"), "start": "a", "limits": limits,
            "nodes": [{"id": "a", "kind": "agent", "agent": agent}, {"id": "end", "kind": "end", "end_status": "completed"}],
            "edges": [{"id": "done", "source": "a", "target": "end", "is_default": True}]}


async def run_workflow(api: httpx.AsyncClient, spec: dict[str, Any], timeout: float = 120) -> dict[str, Any]:
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text
    r = await api.post("/runs", json={"workflow_id": r.json()["id"]})
    assert r.status_code == 201, r.text
    return await wait_for_run(api, r.json()["id"], timeout=timeout)


def outcome(run: dict[str, Any]) -> tuple[str, str | None]:
    return run["status"], run["status_reason"]


async def events(api: httpx.AsyncClient, run_id: str, kind: str | None = None) -> list[dict[str, Any]]:
    got = (await api.get(f"/runs/{run_id}/events")).json()
    return [e for e in got if kind is None or e["type"] == kind]


# ---------------------------------------------------------------- S3-AC1: each limit, its own status

async def test_s3_ac1_max_steps_ends_a_long_loop(api: httpx.AsyncClient) -> None:
    agent = await agent_with(api, finish(), tools=[])
    spec = {"name": unique("s3-loop"), "start": "a", "limits": {"max_steps": 3},
            "nodes": [{"id": "a", "kind": "agent", "agent": agent["name"]},
                      {"id": "b", "kind": "agent", "agent": agent["name"]},
                      {"id": "stop", "kind": "end", "end_status": "failed"}],
            "edges": [{"id": "ab", "source": "a", "target": "b", "is_default": True},
                      {"id": "ba", "source": "b", "target": "a", "is_default": True, "max_traversals": 10,
                       "on_exhausted": "stop"}]}
    run = await run_workflow(api, spec, timeout=180)
    assert outcome(run) == ("limit_exceeded", "steps"), run
    assert len(run["steps"]) == 3


async def test_s3_ac1_wall_clock_limit_ends_a_running_step(api: httpx.AsyncClient) -> None:
    agent = await agent_with(api, finish({"sleep": 60}), tools=[])
    run = await run_workflow(api, one_node(agent["name"], max_wall_seconds=4), timeout=90)
    assert outcome(run) == ("limit_exceeded", "time"), run
    took = datetime.fromisoformat(run["ended_at"]) - datetime.fromisoformat(run["created_at"])
    assert took < timedelta(seconds=45), "the watchdog, not the sleeping Step, should end the Run"


async def test_s3_ac1_cost_limit_refuses_the_model_call(api: httpx.AsyncClient) -> None:
    agent = await agent_with(api, finish(QUERY))
    run = await run_workflow(api, one_node(agent["name"], max_cost_usd=0.0001))
    assert outcome(run) == ("limit_exceeded", "cost"), run
    assert await events(api, run["id"], "budget_exceeded")


async def test_s3_ac1_token_limit_refuses_the_next_model_call(api: httpx.AsyncClient) -> None:
    agent = await agent_with(api, finish(QUERY, QUERY))
    run = await run_workflow(api, one_node(agent["name"], max_tokens=60))
    assert outcome(run) == ("limit_exceeded", "tokens"), run
    assert run["tokens_in"] + run["tokens_out"] >= 60


async def test_s3_ac1_loop_traversal_limit_without_a_target(api: httpx.AsyncClient) -> None:
    # Saved Workflows must name an on_exhausted target (S6), so this one is stored directly, as an older or
    # imported spec could be: the orchestrator still ends its exhausted loop as limit_exceeded:loops.
    agent = await agent_with(api, finish(), tools=[])
    spec = {"name": unique("s3-loops"), "start": "a",
            "nodes": [{"id": "a", "kind": "agent", "agent": agent["name"]},
                      {"id": "b", "kind": "agent", "agent": agent["name"]}],
            "edges": [{"id": "ab", "source": "a", "target": "b", "is_default": True},
                      {"id": "ba", "source": "b", "target": "a", "is_default": True, "max_traversals": 1}]}
    async with session_scope() as s:
        wf = Workflow(name=spec["name"])
        s.add(wf)
        await s.flush()
        s.add(WorkflowVersion(workflow_id=wf.id, version=1, spec=spec))
        workflow_id = str(wf.id)
    r = await api.post("/runs", json={"workflow_id": workflow_id})
    assert r.status_code == 201, r.text
    run = await wait_for_run(api, r.json()["id"], timeout=180)
    assert outcome(run) == ("limit_exceeded", "loops"), run
    assert [s["node_id"] for s in run["steps"]] == ["a", "b", "a", "b"]


async def test_s3_ac1_iss072_tool_call_cap_ends_the_run(api: httpx.AsyncClient) -> None:
    # ISS-072 (found by the S0 review): admit() refused the extra calls but the Run went on and completed.
    agent = await agent_with(api, finish({"tools": [QUERY, QUERY, QUERY, QUERY]}),
                             limits={"max_tool_calls_per_step": 2})
    run = await run_agent(api, agent)
    assert outcome(run) == ("limit_exceeded", "tool_calls"), run
    assert run["steps"][0]["status"] == "failed" and run["steps"][0]["status_reason"] == "tool_calls"
    assert not run["handoffs"]
    assert sum(1 for c in run["tool_calls"] if c["ok"] and c["tool"] == "query_declines") <= 2


async def test_s3_ac1_iss074_step_timeout_counts_session_start(api: httpx.AsyncClient) -> None:
    # ISS-074 (found by the S0 review): the Step timeout clock started after the runtime session was created.
    agent = await agent_with(api, finish({"sleep": 60}), tools=[], limits={"step_timeout_seconds": 3})
    run = await run_agent(api, agent)
    assert outcome(run) == ("limit_exceeded", "step_timeout"), run
    step = run["steps"][0]
    assert step["status"] == "timed_out"
    took = (datetime.fromisoformat(step["ended_at"]) - datetime.fromisoformat(step["started_at"])).total_seconds()
    assert took < 3 + 6, f"a 3 s Step timeout ended the Step after {took:.1f}s"


# ---------------------------------------------------------------- S3-AC2: the lowest limit applies

async def test_s3_ac2_agent_limit_below_workflow_limit_applies(api: httpx.AsyncClient) -> None:
    agent = await agent_with(api, finish({"tools": [QUERY, QUERY, QUERY]}), limits={"max_tool_calls_per_step": 2})
    run = await run_workflow(api, one_node(agent["name"], max_tool_calls_per_step=10))
    assert outcome(run) == ("limit_exceeded", "tool_calls"), run


async def test_s3_ac2_workflow_limit_below_agent_limit_applies(api: httpx.AsyncClient) -> None:
    agent = await agent_with(api, finish({"tools": [QUERY, QUERY, QUERY]}), limits={"max_tool_calls_per_step": 10})
    run = await run_workflow(api, one_node(agent["name"], max_tool_calls_per_step=2))
    assert outcome(run) == ("limit_exceeded", "tool_calls"), run


async def test_s3_ac2_platform_ceiling_caps_workflow_and_agent_limits(api: httpx.AsyncClient) -> None:
    agent = await agent_with(api, finish(QUERY), limits={"max_tool_calls_per_step": 500})
    run = await run_workflow(api, one_node(agent["name"], max_steps=1000, max_tool_calls_per_step=500))
    assert run["status"] == "completed", run
    assert run["limits"]["max_steps"] == 30  # CEILING_MAX_STEPS
    assert run["limits"]["max_tool_calls_per_step"] == 40  # CEILING_MAX_TOOL_CALLS_PER_STEP


# ---------------------------------------------------------------- S3-AC3: cancel

async def test_s3_ac3_iss075_cancel_stops_within_one_tool_call_and_aborts_the_session(api: httpx.AsyncClient) -> None:
    # ISS-075 (found by the S0 review): a Run cancelled mid-Step ended as plain "cancelled", losing who cancelled it.
    slow = [{"sleep": 0.5, **QUERY} for _ in range(30)]
    agent = await agent_with(api, finish(*slow))
    run_id = (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
    for _ in range(240):
        detail = (await api.get(f"/runs/{run_id}")).json()
        if sum(1 for c in detail["tool_calls"] if c["ok"]) >= 2:
            break
        await asyncio.sleep(0.25)
    r = await api.post(f"/runs/{run_id}/cancel")
    assert r.status_code == 200, r.text
    run = await wait_for_run(api, run_id, timeout=60)
    assert outcome(run) == ("cancelled", "cancelled by ana"), run

    requested = datetime.fromisoformat((await events(api, run_id, "cancel_requested"))[0]["created_at"])
    after = [c for c in run["tool_calls"] if c["ok"] and datetime.fromisoformat(c["created_at"]) > requested]
    assert len(after) <= 1, f"{len(after)} tool calls ran after the cancel"
    assert (await events(api, run_id, "runtime_aborted")), "the OpenCode session must be aborted"
    session_id = await _session_id(run["steps"][0]["id"])
    async with httpx.AsyncClient(base_url=OPENCODE, timeout=10) as oc:
        status = (await oc.get("/session/status")).json()
    assert session_id not in status or status[session_id].get("type") == "idle"


async def _session_id(step_id: str) -> str:
    async with session_scope() as s:
        return (await s.get(Step, uuid.UUID(step_id))).session_id


# ---------------------------------------------------------------- S3-AC4: watchdog

async def _orphan_run(api: httpx.AsyncClient, *, lease_ago: float, started_ago: float = 5.0,
                      approval_wait: float = 0.0, max_wall_seconds: int | None = None) -> str:
    """A Run whose Step is 'running' under a worker that no longer exists (nothing renews its lease)."""
    agent = await agent_with(api, finish(), tools=[])
    async with session_scope() as s:
        # Created and set running in one transaction, so no worker ever sees the Step queued.
        run = await engine.create_run(s, agent_id=uuid.UUID(agent["id"]))
        await s.flush()
        step = (await s.execute(select(Step).where(Step.run_id == run.id))).scalar_one()
        t = engine.now()
        step.status, step.started_at = StepStatus.running, t - timedelta(seconds=started_ago)
        step.lease_until = t - timedelta(seconds=lease_ago)
        run.status, run.started_at = RunStatus.running, t - timedelta(seconds=started_ago)
        limits = dict(run.limits)
        if max_wall_seconds is not None:
            limits["max_wall_seconds"] = max_wall_seconds
        run.limits = limits
        run.state = {**run.state, "approval_wait_seconds": approval_wait}
        return str(run.id)


async def test_s3_ac4_watchdog_ends_a_run_whose_worker_died(api: httpx.AsyncClient) -> None:
    run_id = await _orphan_run(api, lease_ago=5)
    run = await wait_for_run(api, run_id, timeout=30)
    assert outcome(run) == ("failed", "lease_lost"), run
    assert run["steps"][0]["status"] == "failed" and run["steps"][0]["status_reason"] == "lease_lost"
    assert await events(api, run_id, "watchdog")


async def test_s3_ac4_watchdog_ends_a_run_past_its_wall_clock(api: httpx.AsyncClient) -> None:
    run_id = await _orphan_run(api, lease_ago=-600, started_ago=120, max_wall_seconds=60)
    run = await wait_for_run(api, run_id, timeout=30)
    assert outcome(run) == ("limit_exceeded", "time"), run


async def test_s3_ac4_watchdog_excludes_approval_waits_from_wall_clock(api: httpx.AsyncClient) -> None:
    # A18: 120 s since start, but 100 s of it awaiting approval, is 20 s of Run time against a 60 s limit.
    run_id = await _orphan_run(api, lease_ago=-600, started_ago=120, approval_wait=100, max_wall_seconds=60)
    await asyncio.sleep(6)  # several watchdog ticks
    run = (await api.get(f"/runs/{run_id}")).json()
    assert run["status"] == "running", run
    async with session_scope() as s:  # tidy up: no worker owns this Run
        await s.execute(update(Step).where(Step.run_id == uuid.UUID(run_id)).values(
            lease_until=engine.now() - timedelta(seconds=1)))
    assert (await wait_for_run(api, run_id, timeout=30))["status"] == "failed"


# ---------------------------------------------------------------- S3-AC5: retries and typed errors

async def test_s3_ac5_iss078_overloaded_model_is_retried_with_backoff(api: httpx.AsyncClient) -> None:
    # ISS-078 (found by the S0 review): after a scripted error turn the next turn was served twice, and the error
    # counter was process-global, so a second Step (or test) with the same script saw no errors.
    agent = await agent_with(api, [{"status": 529, "times": 2, "retry_after": 0.2}, *finish(QUERY)])
    run = await run_agent(api, agent)
    assert run["status"] == "completed", run
    assert sum(1 for c in run["tool_calls"] if c["tool"] == "query_declines") == 1, "turns must not shift"
    async with session_scope() as s:
        calls = (await s.execute(select(ModelCall).where(ModelCall.run_id == uuid.UUID(run["id"]))
                                 .order_by(ModelCall.created_at))).scalars().all()
    assert calls[0].retries == 2 and calls[0].error is None
    assert await events(api, run["id"], "model_retry")


async def test_s3_ac5_transient_tool_failure_is_retried(api: httpx.AsyncClient) -> None:
    flaky = {"tool": "get_provider_status", "input": {"provider": "PRV_FLAKY"}}
    agent = await agent_with(api, finish(flaky), tools=["get_provider_status"])
    run = await run_agent(api, agent)
    assert run["status"] == "completed", run
    call = next(c for c in run["tool_calls"] if c["tool"] == "get_provider_status")
    assert call["ok"] and call["attempts"] == 3, call


async def test_s3_ac5_permanent_errors_reach_the_agent_typed(api: httpx.AsyncClient) -> None:
    turns = finish({"tool": "get_provider_status", "input": {"provider": "PRV_NOPE"}},
                   {"tool": "get_provider_status", "input": {"provider": "not a code!"}})
    agent = await agent_with(api, turns, tools=["get_provider_status"])
    run = await run_agent(api, agent)
    assert run["status"] == "completed", run
    errors = [(c["error_code"], c["attempts"], c["result"]["error"]["retryable"])
              for c in run["tool_calls"] if c["tool"] == "get_provider_status"]
    assert errors == [("NOT_FOUND", 1, False), ("INVALID_ARGS", 1, False)]
