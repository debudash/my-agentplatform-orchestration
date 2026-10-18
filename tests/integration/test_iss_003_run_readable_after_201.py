"""ISS-003, end to end: a Run answered 201 by POST /runs is readable by the very next request.

Found by: the S1 builder, when GET /runs/{id} returned 404 straight after POST /runs returned 201.
The unit test tests/unit/test_iss_003_commit_before_response.py checks the route scopes; this one checks the HTTP behaviour.
"""

import httpx

from tests.conftest import create_agent, set_script, unique


async def test_iss_003_created_run_is_readable_immediately(api: httpx.AsyncClient) -> None:
    name = unique("iss003")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}},
                                       {"text": "done"}])
    for _ in range(25):
        created = await api.post("/runs", json={"agent_id": agent["id"]})
        assert created.status_code == 201, created.text
        fetched = await api.get(f"/runs/{created.json()['id']}")
        assert fetched.status_code == 200, "a 201 must mean the Run is committed"
        await api.post(f"/runs/{created.json()['id']}/cancel")  # don't leave a backlog for later tests
