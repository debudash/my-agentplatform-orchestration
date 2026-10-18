"""ISS-022: a Run turning `running` is an event, so the UI shows it live.

Found by: S0 spec review (claim_step changed the Run's status without emitting anything).
"""

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run


async def test_iss_022_run_start_is_streamed(api: httpx.AsyncClient) -> None:
    name = unique("iss022")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}},
                                       {"text": "done"}])
    r = await api.post("/runs", json={"agent_id": agent["id"]})
    run = await wait_for_run(api, r.json()["id"])

    types = [e["type"] for e in (await api.get(f"/runs/{run['id']}/events")).json()]
    assert "run_started" in types and types.index("run_started") < types.index("step_started"), types
