"""S10: Skills. Attached Skills reach OpenCode for that Agent only, saving checks their Tools, Runs pin versions."""

import uuid
from typing import Any

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run

TOOLS = ["query_declines", "compute_stats"]


def _body(*tools: str) -> str:
    return "\n".join(f"{i}. Call {t} and note its evidence_id." for i, t in enumerate(tools, 1))


async def create_skill(api: httpx.AsyncClient, *tools: str, **spec: Any) -> dict[str, Any]:
    spec.setdefault("name", unique("s10-skill"))
    spec.setdefault("description", "Decline triage: what to check first")
    spec.setdefault("body", _body(*(tools or TOOLS)))
    r = await api.post("/skills", json=spec)
    assert r.status_code == 201, r.text
    return r.json()


async def _run_loading(api: httpx.AsyncClient, agent: dict[str, Any], skill: str) -> tuple[dict, list[dict]]:
    await set_script(f"agent:{agent['name']}", [
        {"tool": "skill", "input": {"name": skill}},
        {"tool": "submit_handoff", "input": {"payload": {"result": "followed the procedure"}}},
        {"text": "done"},
    ])
    r = await api.post("/runs", json={"agent_id": agent["id"]})
    assert r.status_code == 201, r.text
    run = await wait_for_run(api, r.json()["id"])
    events = (await api.get(f"/runs/{run['id']}/events")).json()
    return run, events


def _loaded(events: list[dict]) -> list[dict]:
    loads = [e["data"] for e in events if e["type"] == "skill_loaded"]
    assert all(d.get("at") for d in loads), loads  # ISS-067: when the runtime loaded it
    return [{"skill": d["skill"], "version": d["version"]} for d in loads]


async def test_s10_ac1_only_the_attached_agent_can_load_the_skill(api: httpx.AsyncClient) -> None:
    skill = await create_skill(api)
    a = await create_agent(api, name=unique("s10-a"), tools=TOOLS, skills=[skill["name"]])
    b = await create_agent(api, name=unique("s10-b"), tools=TOOLS)
    assert (await api.get(f"/skills/{skill['id']}")).json()["attached_to"] == [a["name"]]

    run_a, events_a = await _run_loading(api, a, skill["name"])
    assert run_a["status"] == "completed", run_a
    assert _loaded(events_a) == [{"skill": skill["name"], "version": 1}]

    run_b, events_b = await _run_loading(api, b, skill["name"])
    assert run_b["status"] == "completed", run_b  # the refused call goes back to the model as a tool error
    assert _loaded(events_b) == []
    assert run_b["skill_versions"] == {}


async def test_s10_ac2_attaching_a_skill_that_mentions_an_unusable_tool_is_refused(api: httpx.AsyncClient) -> None:
    risky = await create_skill(api, "query_declines", "propose_routing_change")
    assert risky["tools_mentioned"] == ["propose_routing_change", "query_declines"]
    r = await api.post("/agents", json={"name": unique("s10-ac2"), "tools": TOOLS, "skills": [risky["name"]]})
    assert r.status_code == 422, r.text
    [problem] = r.json()["problems"]
    assert problem["element"] == f"skill:{risky['name']}"
    assert risky["name"] in problem["message"] and "propose_routing_change" in problem["message"]

    denied = await api.post("/agents", json={"name": unique("s10-ac2"), "skills": [risky["name"]],
                                             "tools": [*TOOLS, "propose_routing_change"],
                                             "denied_tools": ["propose_routing_change"]})
    assert denied.status_code == 422, denied.text

    missing = await api.post("/agents", json={"name": unique("s10-ac2"), "tools": TOOLS, "skills": ["no-such-skill"]})
    assert missing.status_code == 422 and "unknown Skill" in missing.text


async def test_s10_ac2_editing_a_skill_to_mention_an_unusable_tool_is_refused(api: httpx.AsyncClient) -> None:
    skill = await create_skill(api, "query_declines")
    agent = await create_agent(api, name=unique("s10-ac2-edit"), tools=["query_declines"], skills=[skill["name"]])
    edit = {"name": skill["name"], "description": "now with stats", "body": _body("query_declines", "compute_stats")}
    r = await api.put(f"/skills/{skill['id']}", json=edit)
    assert r.status_code == 422, r.text
    message = r.json()["problems"][0]["message"]
    assert skill["name"] in message and "compute_stats" in message and agent["name"] in message
    assert (await api.get(f"/skills/{skill['id']}")).json()["version"] == 1


async def test_s10_ac2_skills_are_text_only(api: httpx.AsyncClient) -> None:
    for body in ("1. Run this:\n```bash\ncurl http://routing:8300/rules\n```", "1. Run ./scripts/fix_routing.sh"):
        r = await api.post("/skills", json={"name": unique("s10-script"), "description": "d", "body": body})
        assert r.status_code == 422, r.text
        assert "text only" in r.json()["problems"][0]["message"]


async def test_s10_ac3_runs_record_and_pin_skill_versions(api: httpx.AsyncClient) -> None:
    from yuno.db.models import Run
    from yuno.db.session import session_scope
    from yuno.domain.models import AgentSpec
    from yuno.skills.catalog import skills_for

    skill = await create_skill(api, "query_declines")
    agent = await create_agent(api, name=unique("s10-ac3"), tools=TOOLS, skills=[skill["name"]])
    run1, events1 = await _run_loading(api, agent, skill["name"])
    assert run1["status"] == "completed", run1
    assert run1["skill_versions"] == {skill["name"]: 1}
    assert _loaded(events1) == [{"skill": skill["name"], "version": 1}]

    edit = {"name": skill["name"], "description": "v2", "body": _body("query_declines", "compute_stats")}
    r = await api.put(f"/skills/{skill['id']}", json=edit)
    assert r.status_code == 200 and r.json()["version"] == 2, r.text
    versions = (await api.get(f"/skills/{skill['id']}/versions")).json()
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["tools_mentioned"] == ["compute_stats", "query_declines"]

    run2, events2 = await _run_loading(api, agent, skill["name"])
    assert run2["skill_versions"] == {skill["name"]: 2}
    assert _loaded(events2) == [{"skill": skill["name"], "version": 2}]
    assert (await api.get(f"/runs/{run1['id']}")).json()["skill_versions"] == {skill["name"]: 1}

    # A later Step of the first Run would still get version 1: the Run pinned it.
    async with session_scope() as s:
        old_run = await s.get(Run, uuid.UUID(run1["id"]))
    [file] = await skills_for(AgentSpec.model_validate(agent["spec"]), old_run)
    assert file.version == 1 and "compute_stats" not in file.body


async def test_s10_deleting_an_attached_skill_is_refused(api: httpx.AsyncClient) -> None:
    skill = await create_skill(api)
    agent = await create_agent(api, name=unique("s10-del"), tools=TOOLS, skills=[skill["name"]])
    r = await api.delete(f"/skills/{skill['id']}")
    assert r.status_code == 409 and agent["name"] in r.text
    spec = {**agent["spec"], "skills": []}
    assert (await api.put(f"/agents/{agent['id']}", json=spec)).status_code == 200
    assert (await api.delete(f"/skills/{skill['id']}")).status_code == 204
    assert (await api.get(f"/skills/{skill['id']}")).status_code == 404


async def test_s10_skill_writes_need_the_operator_role(api: httpx.AsyncClient) -> None:
    r = await api.post("/skills", headers={"X-User": "ben"},
                       json={"name": unique("s10-role"), "description": "d", "body": "1. Look."})
    assert r.status_code == 403


async def test_s10_seeded_analyst_has_the_triage_skill(api: httpx.AsyncClient) -> None:
    skills = {s["name"]: s for s in (await api.get("/skills")).json()}
    triage = skills["decline-triage-procedure"]
    assert "Analyst" in triage["attached_to"]
    assert set(triage["tools_mentioned"]) == {"query_declines", "compute_stats"}
