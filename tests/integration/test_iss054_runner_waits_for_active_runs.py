"""ISS-054: the eval runner must stop active Runs before it empties the Run tables.

Found by: S4 review-fix testing (the worker logged "step crashed ... 'NoneType' object has no attribute
'lease_until'" after the runner deleted the Steps of Runs another test had left running).
"""

from pathlib import Path

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run
from tests.integration.test_s4_eval_runner import _runner


async def test_iss054_runner_cancels_and_waits_for_active_runs_first(api: httpx.AsyncClient, tmp_path: Path) -> None:
    name = unique("iss054")
    agent = await create_agent(api, name=name, tools=["compute_stats"])
    await set_script(f"agent:{name}", [  # keeps calling a tool, so the Run is still running when the eval starts
        {"tool": "compute_stats", "input": {"observed_declined": 1, "observed_total": 10, "baseline_rate": 0.1}},
        {"repeat_last": True}])
    run_id = (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
    await wait_for_run(api, run_id, statuses={"running"})

    done = _runner("--mode", "scripted", "--split", "dev", "--cases", "provider-spike-01", "--no-judge", "--out", str(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"cancelled 1 active Run before the eval: {run_id}" in done.stdout
