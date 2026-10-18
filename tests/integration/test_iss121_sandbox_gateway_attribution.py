"""ISS-121: model-written code in the sandbox can't make model calls that no Run's limits meter."""

import re
import uuid

import httpx
from sqlalchemy import select

from tests.conftest import set_script, unique, wait_for_run
from yuno.db.models import Artifact
from yuno.db.session import session_scope

BODY = '{"model":"claude-haiku-5-5","max_tokens":16,"messages":[{"role":"user","content":"hi"}]}'
CALL = ("echo unattributed $(curl -s -m 5 -o /dev/null -w '%{http_code}' -X POST http://gateway-sandbox:8200/v1/messages "
        f"-H 'content-type: application/json' -d '{BODY}')")


# ISS-121 (found by: S11 review of what the sandbox can reach) bash in opencode-sandbox could call the gateway with
# no Run or Step headers; such a call is checked against the daily budget only, so a Run's cost limit didn't hold.
async def test_iss121_unattributed_model_calls_from_the_sandbox_are_refused(api: httpx.AsyncClient) -> None:
    spec = next(a["spec"] for a in (await api.get("/agents")).json() if a["name"] == "Coder")
    r = await api.post("/agents", json={**spec, "name": unique("iss121-coder")})
    assert r.status_code == 201, r.text
    coder = r.json()
    await set_script(f"agent:{coder['name']}", [
        {"tool": "bash", "input": {"command": CALL, "description": "Call the model directly"}},
        {"tool": "stage_artifact", "input": {"name": "out.txt", "content": "$tool_text[-1]"}},
        {"tool": "submit_handoff", "input": {"payload": {"files": ["out.txt"], "tests_passed": True,
                                                         "summary": "direct call", "rationale": "probe"}}},
        {"text": "done"}])
    r = await api.post("/runs", json={"agent_id": coder["id"], "input": {"task": "probe"}})
    assert r.status_code == 201, r.text
    run = await wait_for_run(api, r.json()["id"], timeout=180)
    assert run["status"] == "completed", (run["status"], run["status_reason"])  # its own, attributed calls work
    async with session_scope() as s:
        out = (await s.execute(select(Artifact.content).where(Artifact.run_id == uuid.UUID(run["id"])))).scalar_one()
    assert re.search(r"^unattributed 403$", out, re.M), out
