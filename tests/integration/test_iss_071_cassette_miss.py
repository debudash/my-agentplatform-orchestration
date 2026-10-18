"""ISS-071: a replay Cassette miss was retried by the runtime for 70-100 s instead of failing the Run at once.

Found by: the integrator, running replay evals with a missing Cassette.
The scripted turn `{"replay": true}` answers that one request in replay mode (scripted mode exists only in tests).
"""

from datetime import datetime

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run


async def test_iss071_cassette_miss_fails_the_run_within_seconds(api: httpx.AsyncClient) -> None:
    name = unique("iss071")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"replay": True}])
    r = await api.post("/runs", json={"agent_id": agent["id"]})
    run = await wait_for_run(api, r.json()["id"], timeout=150)
    assert (run["status"], run["status_reason"]) == ("failed", "cassette_miss"), run

    events = (await api.get(f"/runs/{run['id']}/events")).json()
    misses = [datetime.fromisoformat(e["created_at"]) for e in events if e["type"] == "cassette_miss"]
    finished = next(datetime.fromisoformat(e["created_at"]) for e in events if e["type"] == "run_finished")
    assert len(misses) == 1, "the miss must not be retried"
    assert (finished - misses[0]).total_seconds() < 15
