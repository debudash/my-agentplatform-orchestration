"""S3 review: runtime slots must never let one Step's session act as another Step. Each test names its ISS ID."""

import asyncio
import uuid
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import Run, RuntimeSlot, Step
from yuno.db.session import session_scope
from yuno.domain.models import RunStatus, StepStatus
from yuno.orchestrator import engine
from yuno.runtime import slots

OPENCODE = "http://opencode:4096"
GATEWAY = "http://gateway:8200"
SUBMIT = {"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}


async def _agent(api: httpx.AsyncClient, turns: list[dict[str, Any]]) -> dict[str, Any]:
    name = unique("s3sec")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", turns)
    return agent


async def _start(api: httpx.AsyncClient, agent: dict[str, Any], **run_input: Any) -> str:
    r = await api.post("/runs", json={"agent_id": agent["id"], "input": run_input})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _steps(run_id: str) -> list[Step]:
    async with session_scope() as s:
        return list((await s.execute(select(Step).where(Step.run_id == uuid.UUID(run_id))
                                     .order_by(Step.seq))).scalars())


async def _running_step(run_id: str) -> Step:
    for _ in range(480):
        steps = await _steps(run_id)
        if steps and steps[0].status == StepStatus.running and steps[0].session_id:
            return steps[0]
        await asyncio.sleep(0.25)
    raise AssertionError(f"run {run_id} never started a session")


async def _directory(session_id: str) -> str:
    async with httpx.AsyncClient(base_url=OPENCODE, timeout=10) as oc:
        return (await oc.get(f"/session/{session_id}")).json()["directory"]


async def test_iss082_a_step_ended_by_an_exception_never_hands_its_slot_on(api: httpx.AsyncClient) -> None:
    # ISS-082 (found by the S3 review): an unexpected exception reached `finally` with no stop reason, so the slot
    # went back to the pool while its session was still running; the next Step got the same token.
    agent = await _agent(api, [{"sleep": 20}, SUBMIT, {"text": "done"}])
    failed = await wait_for_run(api, await _start(api, agent, _yuno_test_fault="supervise"), timeout=120)
    assert (failed["status"], failed["status_reason"]) == ("failed", "worker error"), failed
    await set_script(f"agent:{agent['name']}", [SUBMIT, {"text": "done"}])
    after = await wait_for_run(api, await _start(api, agent), timeout=120)
    assert after["status"] == "completed", after
    first, second = (await _steps(failed["id"]))[0], (await _steps(after["id"]))[0]
    assert await _directory(first.session_id) != await _directory(second.session_id)


async def test_iss083_an_expired_slot_lease_is_retired_not_reused() -> None:
    # ISS-083 (found by the S3 review): lease() handed out a slot whose lease had lapsed, while the dead worker's
    # session there could still be running.
    config, token = f"iss083-{uuid.uuid4().hex}", uuid.uuid4().hex
    async with session_scope() as s:
        s.add(RuntimeSlot(token=token, config_hash=config, slot=0, base_url=OPENCODE,
                          directory=f"/workspace/slots/iss083/{token[:8]}", step_id=uuid.uuid4(),
                          session_id="ses_iss083_stale", leased_until=engine.now() - timedelta(seconds=60)))
    fresh = await slots.lease(config, OPENCODE, uuid.uuid4(), 30, 4)
    assert fresh.token != token
    await slots.retire(fresh.token)
    for _ in range(40):  # the watchdog aborts the stale session and retires the slot
        async with session_scope() as s:
            if await s.get(RuntimeSlot, token) is None:
                return
        await asyncio.sleep(0.5)
    raise AssertionError("the expired slot was never retired")


async def test_iss085_a_step_whose_run_ended_elsewhere_is_stopped(api: httpx.AsyncClient) -> None:
    # ISS-085 (found by the S3 review): the watchdog could end a Run while skipping its locked Step, and the Step's
    # Agent kept working (and calling tools) for a Run that was over.
    agent = await _agent(api, [{"sleep": 40}, SUBMIT, {"text": "done"}])
    run_id = await _start(api, agent)
    step = await _running_step(run_id)
    async with session_scope() as s:  # end the Run only, as a watchdog that could not lock the Step would
        run = await s.get(Run, uuid.UUID(run_id), with_for_update=True)
        await engine.finish_run(s, run, RunStatus.limit_exceeded, "time")
    for _ in range(40):
        events = (await api.get(f"/runs/{run_id}/events")).json()
        if any(e["type"] == "runtime_aborted" for e in events):
            break
        await asyncio.sleep(0.5)
    else:
        raise AssertionError("the Step kept running after its Run ended")
    for _ in range(40):  # the worker's final write follows the abort
        step = (await _steps(run_id))[0]
        if step.status != StepStatus.running:
            break
        await asyncio.sleep(0.5)
    assert step.status == StepStatus.aborted and not (await api.get(f"/runs/{run_id}")).json()["handoffs"]


async def test_iss086_the_warmup_marker_on_an_attributed_request_gets_no_canned_answer(api: httpx.AsyncClient) -> None:
    # ISS-086 (found by the S3 review): any request with `x-yuno-purpose: warmup` got the canned, unmetered answer,
    # even one attributed to a Step, so an Agent's calls could bypass budgets and metering.
    agent = await _agent(api, [{"text": "the normal path"}])
    async with session_scope() as s:
        run = await engine.create_run(s, agent_id=uuid.UUID(agent["id"]))
        await s.flush()
        step = (await s.execute(select(Step).where(Step.run_id == run.id))).scalar_one()
        step.status, run.status = StepStatus.submitted, RunStatus.completed
        step_id = str(step.id)
    body = {"model": "claude-haiku-5-5", "max_tokens": 100, "messages": [{"role": "user", "content": "hi"}]}
    async with httpx.AsyncClient(base_url=GATEWAY, timeout=30) as c:
        r = await c.post("/v1/messages", json=body, headers={"x-yuno-step": step_id, "x-yuno-purpose": "warmup"})
    assert r.status_code == 200 and r.json()["content"][0]["text"] == "the normal path"


async def test_s3_concurrent_steps_of_one_config_never_share_a_slot(api: httpx.AsyncClient) -> None:
    agent = await _agent(api, [{"sleep": 6}, SUBMIT, {"text": "done"}])
    run_ids = [await _start(api, agent) for _ in range(3)]
    runs = [await wait_for_run(api, run_id, timeout=180) for run_id in run_ids]
    assert all(r["status"] == "completed" for r in runs), runs
    steps = [(await _steps(r["id"]))[0] for r in runs]
    windows = sorted([(s.started_at, s.ended_at, await _directory(s.session_id)) for s in steps])
    for (a_start, a_end, a_dir), (b_start, _, b_dir) in zip(windows, windows[1:], strict=False):
        if b_start < a_end:  # overlapping Steps
            assert a_dir != b_dir
    assert any(b[0] < a[1] for a, b in zip(windows, windows[1:], strict=False)), "the Steps never overlapped"
