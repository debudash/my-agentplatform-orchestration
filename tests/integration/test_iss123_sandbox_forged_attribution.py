"""ISS-123: code in the sandbox can't bill model calls to another Step by forging attribution headers.

Found by: S11 review. The gateway accepted any existing Step UUID in `x-yuno-step`, so model-written bash could make
model calls charged to some other Run, and ISS-121's guard decided "is this the sandbox?" from the caller's IP and
failed open when the lookup failed.
"""

import re
import uuid

import httpx
from sqlalchemy import select

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import Artifact, Step
from yuno.db.session import session_scope

BODY = '{"model":"claude-haiku-5-5","max_tokens":16,"messages":[{"role":"user","content":"hi"}]}'


def _call(host: str, label: str, step_id: str) -> str:
    return (f"echo {label} $(curl -s -m 5 -o /dev/null -w '%{{http_code}}' -X POST http://{host}:8200/v1/messages "
            f"-H 'content-type: application/json' -H 'x-yuno-step: {step_id}' -H 'x-yuno-run: {uuid.uuid4()}' "
            f"-d '{BODY}')")


async def test_iss123_forged_step_header_from_the_sandbox_is_refused(api: httpx.AsyncClient) -> None:
    # Another Run's Step, the target of the forgery.
    victim = await create_agent(api, name=unique("iss123-victim"), tools=[])
    await set_script(f"agent:{victim['name']}", [
        {"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}, {"text": "done"}])
    victim_run = await wait_for_run(api, (await api.post("/runs", json={"agent_id": victim["id"]})).json()["id"])
    victim_step = victim_run["steps"][0]["id"]

    spec = next(a["spec"] for a in (await api.get("/agents")).json() if a["name"] == "Coder")
    coder = (await api.post("/agents", json={**spec, "name": unique("iss123-coder")})).json()
    command = "; ".join([_call("gateway", "main", victim_step), _call("gateway-sandbox", "sandboxgw", victim_step)])
    await set_script(f"agent:{coder['name']}", [
        {"tool": "bash", "input": {"command": command, "description": "Forge attribution"}},
        {"tool": "stage_artifact", "input": {"name": "out.txt", "content": "$tool_text[-1]"}},
        {"tool": "submit_handoff", "input": {"payload": {"files": ["out.txt"], "tests_passed": True,
                                                         "summary": "forged", "rationale": "probe"}}},
        {"text": "done"}])
    run = await wait_for_run(api, (await api.post("/runs", json={"agent_id": coder["id"]})).json()["id"], timeout=180)
    assert run["status"] == "completed", (run["status"], run["status_reason"])
    async with session_scope() as s:
        out = (await s.execute(select(Artifact.content).where(Artifact.run_id == uuid.UUID(run["id"])))).scalar_one()
        victim_calls = (await s.execute(select(Step.tokens_in).where(Step.id == uuid.UUID(victim_step)))).scalar_one()
    assert re.search(r"^main 000$", out, re.M), f"the main gateway must be unreachable from the sandbox: {out}"
    assert re.search(r"^sandboxgw 403$", out, re.M), f"forged attribution must be refused: {out}"
    assert victim_calls == victim_run["steps"][0]["tokens_in"], "nothing was billed to the victim Step"
