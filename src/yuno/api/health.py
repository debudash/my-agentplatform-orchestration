"""The model gateway as the API sees it: its mode, or 'unreachable'. Cached briefly so polling stays cheap."""

import asyncio
import time

import httpx

from yuno.settings import get_settings

CACHE_SECONDS = 2.0
_cached: tuple[float, str] | None = None
_refresh = asyncio.Lock()


async def gateway_mode() -> str:
    """The gateway reports its own mode: only it knows whether a model key is set (the API never holds one)."""
    global _cached
    async with _refresh:  # one check at a time; concurrent callers share its answer
        if _cached and time.monotonic() - _cached[0] < CACHE_SECONDS:
            return _cached[1]
        try:
            async with httpx.AsyncClient(base_url=get_settings().gateway_url, timeout=3.0) as client:
                r = await client.get("/healthz")
                mode = r.json().get("mode", "unknown") if r.status_code == 200 else "unreachable"
        except httpx.HTTPError:
            mode = "unreachable"
        _cached = (time.monotonic(), mode)
        return mode
