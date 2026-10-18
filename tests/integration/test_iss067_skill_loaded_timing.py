"""ISS-067: skill_loaded carries when the load happened and is recorded even when the Step is cut off."""

from datetime import datetime

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run
from tests.integration.test_s10_skills import TOOLS, create_skill


# ISS-067 (found by: S10 /code-review) loads were only read after a prompt returned: a timed-out Step lost them,
# and the event's time was when the prompt ended, not when the Skill loaded.
async def test_iss067_a_load_before_a_step_timeout_is_traced_with_its_own_time(api: httpx.AsyncClient) -> None:
    skill = await create_skill(api, "query_declines")
    agent = await create_agent(api, name=unique("iss067"), tools=TOOLS, skills=[skill["name"]],
                               limits={"step_timeout_seconds": 60})  # room for a slow OpenCode start
    await set_script(f"agent:{agent['name']}", [
        {"tool": "skill", "input": {"name": skill["name"]}},
        {"status": 529, "times": 1000},  # the model "stays overloaded": OpenCode keeps retrying until the timeout
    ])
    run_id = (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
    run = await wait_for_run(api, run_id, timeout=180)
    assert run["status"] == "limit_exceeded" and run["status_reason"] == "step_timeout", run

    events = (await api.get(f"/runs/{run_id}/events")).json()
    [loaded] = [e for e in events if e["type"] == "skill_loaded"]
    assert loaded["data"]["skill"] == skill["name"] and loaded["data"]["version"] == 1
    at = datetime.fromisoformat(loaded["data"]["at"])
    started, finished = (datetime.fromisoformat(next(e["created_at"] for e in events if e["type"] == t))
                         for t in ("step_started", "step_finished"))
    assert started <= at <= finished
