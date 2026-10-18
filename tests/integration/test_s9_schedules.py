"""S9: schedules start Runs on time, exactly once per fire time, catch up once or skip, and are manageable.

The worker container runs the same scheduler tick against this database, so these tests count Runs per
schedule id and never assume theirs was the only tick. Every schedule a test creates is deleted afterwards.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update

from tests.conftest import API, create_agent, set_script, unique, wait_for_run
from yuno.db.models import Event, Run, Schedule
from yuno.db.session import session_scope
from yuno.scheduler.firing import tick

CREATED: list[str] = []
DONE = [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}, {"text": "done"}]


@pytest.fixture(autouse=True)
async def delete_created_schedules():
    yield
    async with httpx.AsyncClient(base_url=API, headers={"X-User": "ana"}) as client:
        for schedule_id in CREATED:
            await client.delete(f"/schedules/{schedule_id}")
    CREATED.clear()


def utcnow() -> datetime:
    return datetime.now(UTC)


async def scripted_agent(api: httpx.AsyncClient) -> dict[str, Any]:
    name = unique("s9-agent")
    await set_script(f"agent:{name}", DONE)
    return await create_agent(api, name=name, tools=[])


async def create_schedule(api: httpx.AsyncClient, target: dict[str, Any], **spec: Any) -> dict[str, Any]:
    spec.setdefault("name", unique("s9"))
    spec.setdefault("target_kind", "agent")
    r = await api.post("/schedules", json={"target_id": target["id"], **spec})
    assert r.status_code == 201, r.text
    CREATED.append(r.json()["id"])
    return r.json()


async def runs_for(schedule_id: str) -> list[Run]:
    async with session_scope() as s:
        return list((await s.execute(select(Run).where(Run.schedule_id == uuid.UUID(schedule_id))
                                     .order_by(Run.created_at))).scalars())


async def schedule_row(schedule_id: str) -> Schedule:
    async with session_scope() as s:
        return await s.get(Schedule, uuid.UUID(schedule_id))


async def set_next_fire(schedule_id: str, at: datetime) -> None:
    async with session_scope() as s:
        await s.execute(update(Schedule).where(Schedule.id == uuid.UUID(schedule_id)).values(next_fire_at=at))


async def wait_until(predicate, timeout: float = 30.0):  # noqa: ANN001, ANN201
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        result = await predicate()
        if result:
            return result
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"condition not met after {timeout}s")
        await asyncio.sleep(0.5)


async def schedule_events(schedule_id: str, type_: str) -> list[Event]:
    async with session_scope() as s:
        return list((await s.execute(select(Event).where(
            Event.type == type_, Event.data["schedule_id"].astext == schedule_id))).scalars())


async def test_s9_ac1_interval_schedule_starts_runs_on_time(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="2")
    try:
        runs = await wait_until(lambda: runs_for(sched["id"]), timeout=20)
    finally:
        await api.post(f"/schedules/{sched['id']}/disable")
    first = runs[0]
    assert first.trigger["kind"] == "schedule" and first.trigger["by"] == "ana"  # the creator is the starter (S7)
    assert first.triggered_by == f"schedule:{sched['name']}"
    assert first.fire_time is not None
    assert (first.created_at - first.fire_time).total_seconds() < 6  # the tick runs every 2 s
    done = await wait_for_run(api, str(first.id))
    assert done["status"] == "completed" and done["trigger_kind"] == "schedule"


async def test_s9_ac1_once_after_delay_fires_exactly_once_and_disables(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="once", expr="+2")
    assert sched["description"].startswith("once at ")

    async def disabled() -> bool:
        return not (await schedule_row(sched["id"])).enabled

    await wait_until(disabled, timeout=20)
    await tick()
    await asyncio.sleep(3)
    runs = await runs_for(sched["id"])
    assert len(runs) == 1
    row = await schedule_row(sched["id"])
    assert row.next_fire_at is None and row.last_fired_at == runs[0].fire_time


async def test_s9_ac1_cron_schedule_starts_a_workflow_run(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    wf = await api.post("/workflows", json={
        "name": unique("s9-wf"), "start": "a",
        "nodes": [{"id": "a", "kind": "agent", "agent": agent["name"]},
                  {"id": "done", "kind": "end", "end_status": "completed"}],
        "edges": [{"id": "finish", "source": "a", "target": "done", "is_default": True}]})
    assert wf.status_code == 201, wf.text
    sched = await create_schedule(api, wf.json(), target_kind="workflow", kind="cron", expr="0 9 * * *",
                                  timezone="Europe/London")
    assert datetime.fromisoformat(sched["next_fire_at"]) > utcnow()
    due = (utcnow() - timedelta(minutes=1)).replace(microsecond=0)
    await set_next_fire(sched["id"], due)  # force the fire into the past instead of waiting for 09:00
    await tick()
    runs = await wait_until(lambda: runs_for(sched["id"]))
    assert len(runs) == 1 and runs[0].fire_time == due and runs[0].workflow_version_id is not None
    assert (await schedule_row(sched["id"])).next_fire_at > utcnow()
    assert (await wait_for_run(api, str(runs[0].id)))["status"] == "completed"


async def test_s9_ac2_concurrent_ticks_and_a_replay_never_duplicate_a_fire(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="3600")
    fire_time = (utcnow() - timedelta(seconds=5)).replace(microsecond=0)
    await set_next_fire(sched["id"], fire_time)
    await asyncio.gather(tick(), tick(), tick())  # plus the worker container's own tick

    async def moved_on() -> bool:
        return (await schedule_row(sched["id"])).next_fire_at > utcnow()

    await wait_until(moved_on)
    # A restart that lost the advance: the same fire time comes due again.
    await set_next_fire(sched["id"], fire_time)
    await asyncio.gather(tick(), tick())
    await wait_until(moved_on)

    runs = await runs_for(sched["id"])
    assert [r.fire_time for r in runs] == [fire_time]
    duplicates = await schedule_events(sched["id"], "schedule_skipped")
    assert duplicates and all(e.data["reason"] == "duplicate" for e in duplicates)
    async with session_scope() as s:
        per_fire = (await s.execute(select(func.count()).select_from(Run).where(
            Run.schedule_id == uuid.UUID(sched["id"]), Run.fire_time == fire_time))).scalar()
    assert per_fire == 1


async def test_s9_ac3_missed_fires_are_caught_up_once(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="60", catch_up="once")
    first = (utcnow() - timedelta(seconds=600)).replace(microsecond=0)  # ten intervals of downtime
    await set_next_fire(sched["id"], first)
    await tick()
    runs = await wait_until(lambda: runs_for(sched["id"]))
    await tick()
    assert len(await runs_for(sched["id"])) == 1
    assert runs[0].fire_time == first + timedelta(seconds=600)  # the most recent missed fire, not the oldest
    row = await schedule_row(sched["id"])
    assert row.next_fire_at > utcnow() and row.next_fire_at == runs[0].fire_time + timedelta(seconds=60)


async def test_s9_ac3_missed_fires_are_skipped_when_configured(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="60", catch_up="skip")
    await set_next_fire(sched["id"], (utcnow() - timedelta(seconds=600)).replace(microsecond=0))
    await tick()
    skipped = await wait_until(lambda: schedule_events(sched["id"], "schedule_skipped"))
    assert skipped[0].data["reason"] == "missed" and skipped[0].data["missed"] >= 10
    assert skipped[0].run_id is None
    assert (await schedule_row(sched["id"])).next_fire_at > utcnow()
    await tick()
    assert await runs_for(sched["id"]) == []


async def test_s9_ac4_api_describes_and_manages_schedules(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="900")
    assert sched["description"] == "every 15 min" and sched["enabled"] is True
    assert sched["target_name"] == agent["name"]
    eta = datetime.fromisoformat(sched["next_fire_at"]) - utcnow()
    assert timedelta(minutes=14) < eta <= timedelta(minutes=15)

    cron = await create_schedule(api, agent, kind="cron", expr="0 9 * * MON-FRI", timezone="Europe/London")
    assert cron["description"] == "weekdays at 09:00 (Europe/London)"
    assert any(s["id"] == cron["id"] for s in (await api.get("/schedules")).json())

    off = (await api.post(f"/schedules/{sched['id']}/disable")).json()
    assert off["enabled"] is False
    on = (await api.post(f"/schedules/{sched['id']}/enable")).json()
    assert on["enabled"] is True and on["next_fire_at"]

    r = await api.post(f"/schedules/{sched['id']}/fire-now")
    assert r.status_code == 201, r.text
    run = await wait_for_run(api, r.json()["id"])
    assert run["trigger_kind"] == "schedule" and run["triggered_by"] == "ana" and run["status"] == "completed"
    assert (await api.get(f"/schedules/{sched['id']}")).json()["last_fired_at"]

    edited = await api.put(f"/schedules/{sched['id']}", json={
        "name": sched["name"], "kind": "interval", "expr": "7200", "target_kind": "agent", "target_id": agent["id"]})
    assert edited.status_code == 200 and edited.json()["description"] == "every 2 h"

    assert (await api.delete(f"/schedules/{cron['id']}")).status_code == 204
    assert (await api.get(f"/schedules/{cron['id']}")).status_code == 404
    assert (await api.delete(f"/schedules/{sched['id']}")).status_code == 204  # it has a fire-now Run


async def test_s9_ac4_invalid_schedules_are_rejected_clearly(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    base = {"name": unique("s9-bad"), "target_kind": "agent", "target_id": agent["id"]}
    bad_cron = await api.post("/schedules", json={**base, "kind": "cron", "expr": "every day"})
    assert bad_cron.status_code == 422 and "invalid cron expression" in bad_cron.json()["detail"]
    bad_tz = await api.post("/schedules", json={**base, "kind": "cron", "expr": "0 9 * * *", "timezone": "Mars/X"})
    assert bad_tz.status_code == 422 and "unknown timezone" in bad_tz.json()["detail"]
    past = await api.post("/schedules", json={**base, "kind": "once", "expr": "2020-01-01T00:00:00"})
    assert past.status_code == 422 and "past" in past.json()["detail"]
    missing = await api.post("/schedules", json={**base, "kind": "interval", "expr": "60",
                                                 "target_id": str(uuid.uuid4())})
    assert missing.status_code == 422 and "unknown Agent" in missing.json()["detail"]
    approver = await api.post("/schedules", headers={"X-User": "ben"}, json={**base, "kind": "interval", "expr": "60"})
    assert approver.status_code == 403


async def test_s9_ac3_skip_never_drops_a_fire_that_is_only_late(api: httpx.AsyncClient) -> None:
    # A 2 s interval with a 2 s tick is routinely one fire behind; that is lag, not downtime.
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="2", catch_up="skip")
    await asyncio.sleep(10)
    await api.post(f"/schedules/{sched['id']}/disable")
    assert len(await runs_for(sched["id"])) >= 3
    assert [e for e in await schedule_events(sched["id"], "schedule_skipped") if e.data["reason"] == "missed"] == []


async def test_s9_ac1_a_broken_schedule_does_not_stall_the_others(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    good = await create_schedule(api, agent, kind="interval", expr="3600")
    due = (utcnow() - timedelta(seconds=5)).replace(microsecond=0)
    async with session_scope() as s:
        broken = Schedule(name=unique("s9-broken"), kind="interval", expr="3600", timezone="UTC",
                          target_kind="nonsense", target_id=uuid.uuid4(), next_fire_at=due)
        s.add(broken)
        await s.flush()
        broken_id = str(broken.id)
    CREATED.append(broken_id)
    await set_next_fire(good["id"], due)
    await tick()

    runs = await wait_until(lambda: runs_for(good["id"]))
    assert [r.fire_time for r in runs] == [due]
    failed = await wait_until(lambda: schedule_events(broken_id, "schedule_failed"))
    assert failed[0].data["action"] == "advanced"
    row = await schedule_row(broken_id)
    assert row.enabled and row.next_fire_at > utcnow()


async def test_s9_ac1_a_deleted_target_disables_the_schedule(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="3600")
    assert (await api.delete(f"/agents/{agent['id']}")).status_code == 204
    await set_next_fire(sched["id"], (utcnow() - timedelta(seconds=5)).replace(microsecond=0))
    await tick()

    async def disabled() -> bool:
        return not (await schedule_row(sched["id"])).enabled

    await wait_until(disabled)
    failed = await schedule_events(sched["id"], "schedule_failed")
    assert failed and "unknown Agent" in failed[0].data["reason"] and failed[0].data["action"] == "disabled"
    assert await runs_for(sched["id"]) == []
    listed = next(s for s in (await api.get("/schedules")).json() if s["id"] == sched["id"])
    assert listed["enabled"] is False and listed["target_name"] is None


async def test_s9_ac4_editing_without_changing_timing_keeps_the_next_fire(api: httpx.AsyncClient) -> None:
    agent = await scripted_agent(api)
    sched = await create_schedule(api, agent, kind="interval", expr="900")
    body = {"kind": "interval", "expr": "900", "target_kind": "agent", "target_id": agent["id"],
            "input": {"question": "status?"}}
    await asyncio.sleep(1.1)
    renamed = (await api.put(f"/schedules/{sched['id']}", json={**body, "name": unique("s9-renamed")})).json()
    assert renamed["next_fire_at"] == sched["next_fire_at"] and renamed["input"] == {"question": "status?"}
    retimed = (await api.put(f"/schedules/{sched['id']}", json={**body, "name": "x", "expr": "600"})).json()
    assert retimed["next_fire_at"] != sched["next_fire_at"] and retimed["description"] == "every 10 min"
    assert (await api.get(f"/schedules/{uuid.uuid4()}")).json()["detail"] == "unknown Schedule"
