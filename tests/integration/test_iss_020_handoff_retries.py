"""ISS-020: rejected submit_handoff calls count against handoff_retries, atomically per Step.

Found by: S0 spec review (invalid submissions were never counted); the race by the S1 code review.
"""

from typing import Any

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run

BAD = {"tool": "submit_handoff", "input": {"payload": {"wrong_field": 1}}}
GOOD = {"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}}


async def _run(api: httpx.AsyncClient, turns: list, retries: int) -> tuple[dict[str, Any], list[str]]:
    name = unique("iss020")
    agent = await create_agent(api, name=name, tools=[], limits={"handoff_retries": retries})
    await set_script(f"agent:{name}", turns)
    r = await api.post("/runs", json={"agent_id": agent["id"]})
    assert r.status_code == 201, r.text
    run = await wait_for_run(api, r.json()["id"])
    types = [e["type"] for e in (await api.get(f"/runs/{run['id']}/events")).json()]
    return run, types


async def test_iss_020_rejected_submissions_use_up_handoff_retries(api: httpx.AsyncClient) -> None:
    run, types = await _run(api, [BAD, BAD, BAD, GOOD, {"text": "done"}], retries=2)

    assert run["status"] == "failed" and run["status_reason"] == "no valid handoff", run
    assert run["handoffs"] == [], "a valid submission after the retries are used up must be refused"
    assert types.count("handoff_rejected") == 3 and types.count("handoff_retries_exhausted") == 1


async def test_iss_020_concurrent_submissions_store_one_handoff(api: httpx.AsyncClient) -> None:
    run, _ = await _run(api, [{"tools": [GOOD, GOOD]}, {"text": "done"}], retries=2)

    assert run["status"] == "completed", run
    assert len(run["handoffs"]) == 1
    submits = [c for c in run["tool_calls"] if c["tool"] == "submit_handoff"]
    assert len(submits) == 2 and all(c["ok"] for c in submits)


async def test_iss_020_no_handoff_on_a_step_whose_retries_ran_out(api: httpx.AsyncClient) -> None:
    for _ in range(3):  # the two calls race; whichever wins, the outcome must be consistent
        run, types = await _run(api, [{"tools": [BAD, GOOD]}, {"text": "done"}], retries=0)
        exhausted = "handoff_retries_exhausted" in types
        assert not (exhausted and run["handoffs"]), (types, run["handoffs"])
        assert run["status"] == ("failed" if exhausted else "completed"), run
