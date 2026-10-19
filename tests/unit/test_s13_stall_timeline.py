"""S13: a Run that ends lease_lost or limit_exceeded:time keeps its event timeline in the report (ISSUE_LOG open finding)."""

import asyncio

import httpx
from evals.runner import STALL_REASONS, _timeline


def test_s13_stalled_runs_keep_a_timeline() -> None:
    events = [{"created_at": "2026-10-19T00:00:00+00:00", "type": "run_started", "step_id": None},
              {"created_at": "2026-10-19T00:00:31.5+00:00", "type": "watchdog", "step_id": "1234567890ab"}]
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=events))

    async def timeline() -> list[str]:
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            return await _timeline(client, "run")

    assert asyncio.run(timeline()) == ["+0.0s run_started", "+31.5s watchdog step 12345678"]
    assert set(STALL_REASONS) == {"lease_lost", "time"}
