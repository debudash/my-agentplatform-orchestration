"""The model gateway as the API sees it: its last known mode, or 'unreachable' / 'unknown'.

ISS-103: every /readyz and /ops/summary caller used to queue on a lock held across the gateway health call, so one
slow round trip delayed them all. Callers now read the last known answer without any I/O; when it is stale, one
background task refreshes it (never more than one at a time), and readiness is "database ok + last known gateway".
"""

import asyncio
import time

import httpx

from yuno.settings import get_settings

CACHE_SECONDS = 2.0
_cached: tuple[float, str] | None = None
_refreshing: asyncio.Task | None = None
_client: httpx.AsyncClient | None = None


async def _refresh() -> None:
    global _cached, _client
    # One client for the process: building one per check costs an SSL context on the event loop.
    _client = _client or httpx.AsyncClient(base_url=get_settings().gateway_url, timeout=3.0)
    try:
        r = await _client.get("/healthz")
        mode = r.json().get("mode", "unknown") if r.status_code == 200 else "unreachable"
    except httpx.HTTPError:
        mode = "unreachable"
    _cached = (time.monotonic(), mode)


async def gateway_mode() -> str:
    """The gateway reports its own mode: only it knows whether a model key is set (the API never holds one)."""
    global _refreshing
    stale = _cached is None or time.monotonic() - _cached[0] >= CACHE_SECONDS
    if stale and (_refreshing is None or _refreshing.done()):
        _refreshing = asyncio.create_task(_refresh())
    if _cached is None and _refreshing is not None:  # only the first call after start waits for an answer
        await asyncio.shield(_refreshing)
    return _cached[1] if _cached else "unknown"
