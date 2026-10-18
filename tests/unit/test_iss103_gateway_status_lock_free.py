"""ISS-103: every /readyz and /ops/summary caller queued behind one gateway health round trip.

Found by: S12 /code-review (performance): `gateway_mode()` held an asyncio.Lock across the HTTP call.
"""

import asyncio
import time

import httpx

from yuno.api import health


async def test_iss103_concurrent_callers_never_wait_for_the_gateway(monkeypatch) -> None:
    async def slow_get(self, url, **kwargs):  # noqa: ANN001, ANN003, ANN202
        await asyncio.sleep(1.0)
        return httpx.Response(200, json={"status": "ok", "mode": "scripted"})

    monkeypatch.setattr(httpx.AsyncClient, "get", slow_get)
    monkeypatch.setattr(health, "_cached", (time.monotonic(), "scripted"), raising=False)
    monkeypatch.setattr(health, "CACHE_SECONDS", 0.0)  # every call finds the cache stale

    async def timed() -> tuple[float, str]:
        started = time.monotonic()
        mode = await health.gateway_mode()
        return time.monotonic() - started, mode

    results = await asyncio.gather(*(timed() for _ in range(20)))
    slowest = max(t for t, _ in results)
    modes = [m for _, m in results]
    assert slowest < 0.3, f"a caller waited {slowest:.2f}s for the gateway"
    assert set(modes) == {"scripted"}  # the last known mode is served while it refreshes
