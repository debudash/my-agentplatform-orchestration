"""Stories 36 and 37: filter past Runs; see the versions a Run used. Runs use the scripted model."""

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run

_SUBMIT = [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}, {"text": "done"}]


async def _run(api: httpx.AsyncClient, agent_id: str) -> dict:
    r = await api.post("/runs", json={"agent_id": agent_id, "input": {}})
    assert r.status_code == 201, r.text
    await wait_for_run(api, r.json()["id"])
    return (await api.get(f"/runs/{r.json()['id']}")).json()


async def test_story36_runs_filter_by_status_workflow_and_trigger(api: httpx.AsyncClient) -> None:
    agent = await create_agent(api, name=unique("s36"))
    await set_script(f"agent:{agent['name']}", _SUBMIT)
    run = await _run(api, agent["id"])

    async def ids(**params: str) -> list[str]:
        found = (await api.get("/runs", params={"agent_id": agent["id"], **params})).json()
        return [r["id"] for r in found]

    assert await ids(status=run["status"], workflow=run["workflow"], trigger="manual") == [run["id"]]
    assert await ids(status="failed") == []
    assert await ids(workflow=unique("no-such-workflow")) == []
    assert await ids(trigger="schedule") == []
    await api.delete(f"/agents/{agent['id']}")


async def test_story37_run_detail_names_agent_workflow_and_skill_versions(api: httpx.AsyncClient) -> None:
    agent = await create_agent(api, name=unique("s37"), role="v1")
    await set_script(f"agent:{agent['name']}", _SUBMIT)
    first = await _run(api, agent["id"])
    assert (await api.put(f"/agents/{agent['id']}", json={**agent["spec"], "role": "v2"})).status_code == 200
    second = await _run(api, agent["id"])

    assert [s["agent_version"] for s in first["steps"]] == [1]
    assert [s["agent_version"] for s in second["steps"]] == [2]
    assert isinstance(second["skill_versions"], dict)
    assert "workflow_version" in second
    await api.delete(f"/agents/{agent['id']}")
