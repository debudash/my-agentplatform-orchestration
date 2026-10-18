"""S6b: the Agent editor. Bodies are exactly what the editor form sends; Runs use the scripted model."""

from typing import Any

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run

_SUBMIT = [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}, {"text": "done"}]


def _full_spec(name: str) -> dict[str, Any]:
    """Every AgentSpec field set to a non-default value, as the editor sends it."""
    return {
        "name": name, "role": "Triage analyst", "system_prompt": "Find the cause of decline spikes.",
        "model": "claude-sonnet-5-5", "effort": "high",
        "tools": ["query_declines", "compute_stats", "propose_routing_change"],
        "denied_tools": ["get_provider_status"],
        "output_contract": {"name": "Custom", "requires_evidence": True, "fields": [
            {"name": "summary", "type": "text", "description": "What happened", "required": True,
             "enum_values": [], "item_type": "text"},
            {"name": "score", "type": "number", "description": "", "required": False, "enum_values": [],
             "item_type": "text"},
            {"name": "urgent", "type": "boolean", "description": "", "required": True, "enum_values": [],
             "item_type": "text"},
            {"name": "level", "type": "enum", "description": "", "required": True, "enum_values": ["low", "high"],
             "item_type": "text"},
            {"name": "rates", "type": "list", "description": "", "required": False, "enum_values": [],
             "item_type": "number"}]},
        "limits": {"max_steps": 4, "max_wall_seconds": 120, "max_cost_usd": 0.05, "max_tokens": 20000,
                   "max_tool_calls_per_step": 6, "step_timeout_seconds": 60, "handoff_retries": 1,
                   "model_calls_per_minute": 10, "daily_cost_usd": 1.5},
        "interaction_rules": [{"tool": "query_declines", "autonomous": True},
                              {"tool": "compute_stats", "autonomous": False}],
        "runtime_profile": "sandboxed",
        "skills": [],  # S10 owns Skill validation; an unknown Skill name would be refused there
        "channels": ["telegram"],
        "conversation_retention_hours": 12.0,
        "conversation_max_exchanges": 5,
    }


def _locs(r: httpx.Response) -> set[str]:
    """Field paths of a 422: pydantic `detail[].loc` or catalog `problems[].element`, both as dotted paths."""
    body = r.json()
    if isinstance(body.get("detail"), list):
        return {".".join(str(p) for p in d["loc"][1:]) for d in body["detail"]}
    return {p["element"] for p in body.get("problems", [])}


async def _workflow_using(api: httpx.AsyncClient, agent: str) -> dict[str, Any]:
    spec = {"name": unique("s6b-wf"), "start": "a",
            "nodes": [{"id": "a", "agent": agent}, {"id": "end", "kind": "end", "end_status": "completed"}],
            "edges": [{"id": "e", "source": "a", "target": "end", "is_default": True}]}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text
    return r.json()


async def test_s6b_ac1_create_edit_new_version_and_delete(api: httpx.AsyncClient) -> None:
    name = unique("s6b-crud")
    r = await api.post("/agents", json={"name": name, "role": "first", "tools": ["compute_stats"]})
    assert r.status_code == 201, r.text
    agent = r.json()
    assert agent["version"] == 1

    r = await api.put(f"/agents/{agent['id']}", json={**agent["spec"], "role": "second"})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2 and r.json()["spec"]["role"] == "second"
    assert (await api.get(f"/agents/{agent['id']}")).json()["spec"]["role"] == "second"

    assert (await api.delete(f"/agents/{agent['id']}")).status_code == 204
    assert (await api.get(f"/agents/{agent['id']}")).status_code == 404
    assert name not in {a["name"] for a in (await api.get("/agents")).json()}


async def test_s6b_ac1_deleting_an_agent_in_use_names_the_workflow(api: httpx.AsyncClient) -> None:
    agent = await create_agent(api, name=unique("s6b-used"))
    wf = await _workflow_using(api, agent["name"])
    try:
        r = await api.delete(f"/agents/{agent['id']}")
        assert r.status_code == 409, r.text
        assert wf["name"] in r.json()["detail"]
        assert (await api.get(f"/agents/{agent['id']}")).status_code == 200
    finally:
        await api.delete(f"/workflows/{wf['id']}")
    assert (await api.delete(f"/agents/{agent['id']}")).status_code == 204


async def test_s6b_ac2_every_agent_spec_field_round_trips(api: httpx.AsyncClient) -> None:
    spec = _full_spec(unique("s6b-full"))
    r = await api.post("/agents", json=spec)
    assert r.status_code == 201, r.text
    agent = r.json()
    try:
        assert agent["spec"] == spec
        assert (await api.get(f"/agents/{agent['id']}")).json()["spec"] == spec
        edited = {**spec, "effort": "low", "runtime_profile": "standard", "channels": [],
                  "conversation_retention_hours": None, "conversation_max_exchanges": None,
                  "limits": {**spec["limits"], "daily_cost_usd": None}}
        r = await api.put(f"/agents/{agent['id']}", json=edited)
        assert r.status_code == 200, r.text
        assert r.json()["spec"] == edited and r.json()["version"] == 2
    finally:
        await api.delete(f"/agents/{agent['id']}")


async def test_s6b_ac2_tool_catalogue_marks_side_effecting_tools(api: httpx.AsyncClient) -> None:
    r = await api.get("/tools")
    assert r.status_code == 200, r.text
    tools = {t["name"]: t for t in r.json()}
    assert tools["propose_routing_change"]["side_effecting"] is True
    assert tools["propose_routing_change"]["read_only"] is False
    for read in ("query_declines", "compute_stats", "get_provider_status"):
        assert tools[read]["read_only"] is True and tools[read]["side_effecting"] is False
    assert tools["remember"]["side_effecting"] is False and tools["remember"]["read_only"] is False
    assert "submit_handoff" not in tools  # always available, never chosen
    assert all(t["description"] for t in tools.values())


async def test_s6b_ac2_model_list_has_prices(api: httpx.AsyncClient) -> None:
    r = await api.get("/models")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["price_table_version"]
    assert {m["name"] for m in body["models"]} == {"claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"}  # K7
    haiku = next(m for m in body["models"] if m["name"] == "claude-haiku-5-5")
    assert haiku["input_usd_per_mtok"] > 0 and haiku["output_usd_per_mtok"] > 0


async def test_s6b_ac2_side_effecting_tools_cannot_be_made_autonomous(api: httpx.AsyncClient) -> None:
    spec = {"name": unique("s6b-auto"), "tools": ["propose_routing_change"],
            "interaction_rules": [{"tool": "propose_routing_change", "autonomous": True}]}
    r = await api.post("/agents", json=spec)
    assert r.status_code == 422, r.text
    assert "interaction_rules.0" in _locs(r)
    # Saying it needs approval is redundant but allowed.
    spec["interaction_rules"][0]["autonomous"] = False
    agent = await create_agent(api, **spec)
    await api.delete(f"/agents/{agent['id']}")


async def test_s6b_ac3_invalid_configurations_get_field_level_errors(api: httpx.AsyncClient) -> None:
    base = {"name": unique("s6b-bad")}
    cases = [
        ({"output_contract": {"name": "C", "fields": [{"name": "level", "type": "enum", "enum_values": []}]}},
         "output_contract.fields.0"),
        ({"limits": {"max_steps": -1}}, "limits.max_steps"),
        ({"limits": {"handoff_retries": 9}}, "limits.handoff_retries"),
        ({"conversation_max_exchanges": -2}, "conversation_max_exchanges"),
        ({"effort": "extreme"}, "effort"),
        ({"tools": ["compute_stats", "rm_rf"]}, "tools.1"),
        ({"denied_tools": ["nope"]}, "denied_tools.0"),
        ({"tools": ["compute_stats"], "interaction_rules": [{"tool": "ghost"}]}, "interaction_rules.0"),
        ({"model": "gpt-4"}, "model"),
    ]
    for patch, loc in cases:
        r = await api.post("/agents", json={**base, **patch})
        assert r.status_code == 422, (patch, r.text)
        assert loc in _locs(r), (patch, r.text)
    assert base["name"] not in {a["name"] for a in (await api.get("/agents")).json()}

    agent = await create_agent(api, name=unique("s6b-bad-edit"))
    r = await api.put(f"/agents/{agent['id']}", json={**agent["spec"], "tools": ["rm_rf"]})
    assert r.status_code == 422 and "tools.0" in _locs(r), r.text
    assert (await api.get(f"/agents/{agent['id']}")).json()["version"] == 1
    await api.delete(f"/agents/{agent['id']}")


async def test_s6b_ac4_version_history_and_the_version_each_run_used(api: httpx.AsyncClient) -> None:
    agent = await create_agent(api, name=unique("s6b-hist"), role="v1")
    other = await create_agent(api, name=unique("s6b-other"))
    name = agent["name"]
    await set_script(f"agent:{name}", _SUBMIT)
    await set_script(f"agent:{other['name']}", _SUBMIT)

    async def run(agent_id: str) -> str:
        r = await api.post("/runs", json={"agent_id": agent_id, "input": {}})
        assert r.status_code == 201, r.text
        await wait_for_run(api, r.json()["id"])
        return r.json()["id"]

    first = await run(agent["id"])
    r = await api.put(f"/agents/{agent['id']}", json={**agent["spec"], "role": "v2"})
    assert r.status_code == 200, r.text
    second = await run(agent["id"])
    await run(other["id"])

    versions = (await api.get(f"/agents/{agent['id']}/versions")).json()
    assert [v["version"] for v in versions] == [2, 1]
    assert [v["spec"]["role"] for v in versions] == ["v2", "v1"]
    assert all(v["created_by"] == "ana" for v in versions)

    runs = (await api.get("/runs", params={"agent_id": agent["id"]})).json()
    assert [r["id"] for r in runs] == [second, first]
    by_id = {v["id"]: v["version"] for v in versions}
    assert [by_id[r["agent_versions"][name]] for r in runs] == [2, 1]
    for a in (agent, other):
        await api.delete(f"/agents/{a['id']}")
