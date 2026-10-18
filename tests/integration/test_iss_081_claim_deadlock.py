"""ISS-081: a cancel racing the worker's Step claim deadlocked in Postgres, and the error killed the worker.

Found by: `make test` in S3 (test_iss_003 cancels 25 Runs as fast as it starts them; the worker log showed
"deadlock detected" in claim_step and the worker process exited). claim_step locked the Step, then the Run;
request_cancel and finish_run lock the Run, then update its queued Steps.
"""

import asyncio

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run


async def test_iss081_cancels_racing_claims_never_stop_the_worker(api: httpx.AsyncClient) -> None:
    name = unique("iss081")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}},
                                       {"text": "done"}])

    async def start_and_cancel() -> str:
        run_id = (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
        await api.post(f"/runs/{run_id}/cancel")
        return run_id

    ids: list[str] = []
    for _ in range(4):  # bursts of concurrent start+cancel, so cancels land while the worker claims
        ids += await asyncio.gather(*(start_and_cancel() for _ in range(10)))
    finals = [await wait_for_run(api, run_id, timeout=120) for run_id in ids]
    assert all(r["status"] in ("cancelled", "completed") for r in finals)
    # The worker survived: a fresh Run still completes promptly.
    after = (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
    assert (await wait_for_run(api, after, timeout=120))["status"] == "completed"
