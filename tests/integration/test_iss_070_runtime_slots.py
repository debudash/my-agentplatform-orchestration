"""ISS-070: every Step booted a fresh OpenCode instance (~14 s); Steps of one Agent version now reuse a slot.

Found by: the integrator, timing the scripted test stack (POST /session 6 s + first prompt 8 s per Step).
"""

import httpx
from sqlalchemy import select

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import Step

OPENCODE = "http://opencode:4096"
# The first Step boots the slot's OpenCode instance; the second reuses it. Absolute times swing with machine load
# (a warm Step took 10-15 s on a loaded laptop, a cold one 33-56 s), so the warm Step is compared with the cold one.
# With an instance per Step both are cold and take about as long, so this fails on the old code.
WARM_RATIO = 0.6


async def test_iss070_second_step_of_same_agent_reuses_the_runtime_slot(api: httpx.AsyncClient, db) -> None:  # noqa: ANN001
    name = unique("iss070")
    await create_agent(api, name=name, tools=["query_declines"])
    await set_script(f"agent:{name}", [
        {"tool": "query_declines", "input": {"window_minutes": 60, "group_by": "provider"}},
        {"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}, {"text": "done"}])
    spec = {"name": unique("iss070-wf"), "start": "a",
            "nodes": [{"id": "a", "kind": "agent", "agent": name}, {"id": "b", "kind": "agent", "agent": name},
                      {"id": "end", "kind": "end", "end_status": "completed"}],
            "edges": [{"id": "ab", "source": "a", "target": "b", "is_default": True},
                      {"id": "bend", "source": "b", "target": "end", "is_default": True}]}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text
    r = await api.post("/runs", json={"workflow_id": r.json()["id"]})
    run = await wait_for_run(api, r.json()["id"], timeout=120)
    assert run["status"] == "completed", run

    steps = (await db.execute(select(Step).where(Step.run_id == run["id"]).order_by(Step.seq))).scalars().all()
    assert len(steps) == 2 and all(s.session_id for s in steps)
    async with httpx.AsyncClient(base_url=OPENCODE, timeout=10) as oc:
        dirs = [(await oc.get(f"/session/{s.session_id}")).json()["directory"] for s in steps]
    assert dirs[0] == dirs[1], "the second Step should run in the first Step's (warm) runtime slot"
    first, second = ((s.ended_at - s.started_at).total_seconds() for s in steps)
    assert second < WARM_RATIO * first, f"warm Step {second:.1f}s vs cold Step {first:.1f}s"
