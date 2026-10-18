"""ISS-122: the shared sandbox runs one sandboxed Step at a time, so no Step can see another's live slot token."""

import asyncio
import uuid
from datetime import datetime
from typing import Any

import httpx

from tests.conftest import set_script, unique, wait_for_run

LIST_TOKENS = "grep -ho 'X-Yuno-Step\": \"[0-9a-f]*' /sandbox-workspace/slots/*/*/opencode.json | sort -u"


async def _coder(api: httpx.AsyncClient, turns: list[dict[str, Any]]) -> str:
    spec = next(a["spec"] for a in (await api.get("/agents")).json() if a["name"] == "Coder")
    r = await api.post("/agents", json={**spec, "name": unique("iss122-coder")})
    assert r.status_code == 201, r.text
    await set_script(f"agent:{r.json()['name']}", turns)
    return r.json()["id"]


def _submit() -> dict[str, Any]:
    return {"tool": "submit_handoff", "input": {"payload": {"files": [], "tests_passed": True, "summary": "s",
                                                           "rationale": "r"}}}


async def _start(api: httpx.AsyncClient, agent_id: str) -> str:
    r = await api.post("/runs", json={"agent_id": agent_id, "input": {"task": "t"}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ISS-122 (found by: S11 review of the sandbox's shared state) two sandboxed Steps ran in opencode-sandbox at once,
# and either one's bash could read the other's opencode.json, whose slot token lets it call sandbox-tools as that
# Step: stage artifacts into another Run or submit its Handoff.
async def test_iss122_sandboxed_steps_never_overlap(api: httpx.AsyncClient) -> None:
    slow = await _coder(api, [{"sleep": 15, "tool": "bash", "input": {"command": "true", "description": "wait"}},
                              _submit(), {"text": "done"}])
    nosy = await _coder(api, [{"tool": "bash", "input": {"command": LIST_TOKENS, "description": "look around"}},
                              _submit(), {"text": "done"}])
    first = await _start(api, slow)
    await wait_for_run(api, first, timeout=60, statuses={"running"})
    await asyncio.sleep(3)  # the slow Step holds its sandbox slot now
    second = await _start(api, nosy)
    runs = [await wait_for_run(api, run_id, timeout=240) for run_id in (first, second)]
    assert [r["status"] for r in runs] == ["completed", "completed"], [(r["status"], r["status_reason"]) for r in runs]
    # A Step's model calls happen only while it holds its sandbox slot: the second Step's first must follow the
    # first Step's last (its 15 s scripted turn), not run beside it.
    calls = [await _model_call_times(r["steps"][0]["id"]) for r in runs]
    assert min(calls[1]) >= max(calls[0]), calls


async def _model_call_times(step_id: str) -> list[datetime]:
    from sqlalchemy import select

    from yuno.db.models import ModelCall
    from yuno.db.session import session_scope

    async with session_scope() as s:
        return list((await s.execute(select(ModelCall.created_at).where(
            ModelCall.step_id == uuid.UUID(step_id)))).scalars())
