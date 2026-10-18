"""ISS-021: tool-call rows are redacted before they are stored.

Found by: S0 spec review (ToolCall args and result were stored without redact_obj, unlike events).
"""

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run


async def test_iss_021_tool_call_rows_are_redacted(api: httpx.AsyncClient) -> None:
    name, secret = unique("iss021"), "sk-ant-api03-plantedsecretvalue123"
    agent = await create_agent(api, name=name, tools=["query_declines"])
    await set_script(f"agent:{name}", [
        {"tool": "query_declines", "input": {"window_minutes": 60, "merchant": secret}},
        {"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}, {"text": "done"}])
    r = await api.post("/runs", json={"agent_id": agent["id"]})
    run = await wait_for_run(api, r.json()["id"])

    call = next(c for c in run["tool_calls"] if c["tool"] == "query_declines")
    assert secret not in str(call["args"]) and secret not in str(call["result"]), call
