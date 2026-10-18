"""S4-AC4 end to end: the same Agent run twice through real OpenCode makes the same Cassette keys.

Each Run gets fresh Run, Step and Session IDs, a new workspace directory and new tool-use IDs; the keys the
gateway computes (recorded on model_calls) must still match call for call, or a recording could never replay.
"""

import uuid

import httpx
from sqlalchemy import select

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.db.models import ModelCall
from yuno.db.session import session_scope

STATS = {"observed_declined": 32, "observed_total": 100, "baseline_rate": 0.05}


async def _keys(run_id: str) -> list[str | None]:
    async with session_scope() as s:
        rows = (await s.execute(select(ModelCall.cassette_key).where(ModelCall.run_id == uuid.UUID(run_id))
                                .order_by(ModelCall.created_at))).scalars().all()
    return list(rows)


async def test_s4_ac4_two_runs_of_one_agent_make_the_same_cassette_keys(api: httpx.AsyncClient) -> None:
    name = unique("s4-keys")
    agent = await create_agent(api, name=name, tools=["compute_stats"])
    await set_script(f"agent:{name}", [
        {"tool": "compute_stats", "input": STATS},
        {"tool": "submit_handoff", "input": {"payload": {"result": "rate up, see $evidence[0]",
                                                         "evidence_ids": "$evidence_all"}}},
        {"text": "done"}])
    keys = []
    for _ in range(2):
        r = await api.post("/runs", json={"agent_id": agent["id"], "input": {"question": "is PRV_B up?"}})
        assert r.status_code == 201, r.text
        run = await wait_for_run(api, r.json()["id"])
        assert run["status"] == "completed", run
        keys.append(await _keys(run["id"]))
    first, second = keys
    assert len(first) >= 3 and all(first), first
    assert first == second
