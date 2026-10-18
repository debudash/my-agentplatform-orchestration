"""S0: the tracer bullet. UI → API → worker → OpenCode → gateway → MCP tool → Handoff → SSE."""

import json
from pathlib import Path

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run


async def test_s0_ac1_stack_ready(api: httpx.AsyncClient) -> None:
    assert (await api.get("/readyz")).json()["status"] == "ready"
    async with httpx.AsyncClient(timeout=10) as c:
        assert (await c.get("http://gateway:8200/readyz")).status_code == 200
        assert (await c.get("http://tools:8100/healthz")).status_code == 200
        assert (await c.get("http://opencode:4096/global/health")).json()["healthy"] is True


async def test_s0_ac2_single_agent_run_completes(api: httpx.AsyncClient) -> None:
    name = unique("s0-probe")
    agent = await create_agent(api, name=name, tools=["query_declines"])
    await set_script(f"agent:{name}", [
        {"tool": "query_declines", "input": {"window_minutes": 60, "group_by": "provider"}},
        {"tool": "submit_handoff", "input": {"payload": {"result": "checked", "evidence_ids": []}}},
        {"text": "done"},
    ])
    r = await api.post("/runs", json={"agent_id": agent["id"], "input": {"question": "status?"}})
    assert r.status_code == 201, r.text
    run = await wait_for_run(api, r.json()["id"])

    assert run["status"] == "completed", run
    assert [s["status"] for s in run["steps"]] == ["submitted"]
    calls = [c for c in run["tool_calls"] if c["tool"] == "query_declines"]
    assert calls and calls[0]["ok"] and calls[0]["evidence_id"].startswith("q-")
    assert run["handoffs"][0]["payload"]["result"] == "checked"
    assert run["tokens_in"] > 0 and run["cost_usd"] > 0


async def test_s0_ac3_status_streams_over_sse(api: httpx.AsyncClient) -> None:
    name = unique("s0-sse")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [
        {"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}, {"text": "done"}])
    run_id = (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
    seen: list[str] = []
    async with api.stream("GET", f"/runs/{run_id}/stream", timeout=60) as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        async for line in resp.aiter_lines():
            if line.startswith("event:"):
                seen.append(line.split(":", 1)[1].strip())
            if seen and seen[-1] == "run_finished":
                break
    assert seen[0] == "run_created"
    for expected in ("step_started", "tool_call", "handoff", "step_finished", "run_finished"):
        assert expected in seen, seen


async def test_s0_ac4_openapi_contract_is_exported(api: httpx.AsyncClient) -> None:
    live = (await api.get("/openapi.json")).json()
    exported = json.loads(Path("docs/openapi.json").read_text(encoding="utf-8")) if Path("docs/openapi.json").exists() \
        else json.loads((Path(__file__).parents[2] / "docs" / "openapi.json").read_text(encoding="utf-8"))
    # S0 review (fixed in S12): comparing paths alone let a changed schema or parameter go unexported.
    assert _normalised(exported) == _normalised(live), "run `make openapi` and commit docs/openapi.json"


def _normalised(doc: dict) -> str:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"))
