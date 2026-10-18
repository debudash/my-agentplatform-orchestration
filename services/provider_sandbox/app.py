"""provider-sandbox: `GET /providers/{code}/status`, answered from a seed file.

The default seed is `status.json` next to this file; `PROVIDER_STATUS_FILE` points at another file of the same
shape: `{"<code>": {"status": ..., "incidents": [...]}}`. With `PROVIDER_SANDBOX_FIXTURES=true` (the test stack
only), `PUT /_fixture` swaps in a case's statuses at runtime and `DELETE /_fixture` restores the seed, so each
Eval Case can plant its own incidents.
"""

import itertools
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from services.jsonlog import TraceparentMiddleware

DEFAULT_SEED = Path(__file__).with_name("status.json")
FLAKY = "PRV_FLAKY"


class Incident(BaseModel):
    model_config = ConfigDict(extra="forbid")

    started_at: str
    title: str
    note: str = ""


class ProviderStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    status: Literal["operational", "degraded", "outage"]
    incidents: list[Incident] = Field(default_factory=list)


def load_statuses(path: Path) -> dict[str, ProviderStatus]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {code: ProviderStatus(provider=code, **entry) for code, entry in raw.items()}


class StatusEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["operational", "degraded", "outage"]
    incidents: list[Incident] = Field(default_factory=list)


def create_app() -> FastAPI:
    seed_path = Path(os.environ.get("PROVIDER_STATUS_FILE") or DEFAULT_SEED)
    statuses = load_statuses(seed_path)
    app = FastAPI(title="Provider status sandbox", version="0.1.0")
    app.add_middleware(TraceparentMiddleware)  # log lines carry the calling tool's trace ID (S12)

    if os.environ.get("PROVIDER_SANDBOX_FIXTURES", "").lower() == "true":
        @app.put("/_fixture")
        async def put_fixture(body: dict[str, StatusEntry]) -> dict[str, list[str]]:
            statuses.clear()
            statuses.update({code: ProviderStatus(provider=code, **e.model_dump()) for code, e in body.items()})
            return {"providers": sorted(statuses)}

        @app.delete("/_fixture")
        async def reset_fixture() -> dict[str, list[str]]:
            statuses.clear()
            statuses.update(load_statuses(seed_path))
            return {"providers": sorted(statuses)}

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    flaky_requests = itertools.count()

    @app.get("/providers/{code}/status")
    async def provider_status(code: str) -> ProviderStatus:
        if code == FLAKY:  # fault injection for retry tests: two 503s, then an answer, repeating
            if next(flaky_requests) % 3 < 2:
                raise HTTPException(503, "temporarily unavailable")
            return ProviderStatus(provider=code, status="operational")
        if code not in statuses:
            raise HTTPException(404, f"unknown provider {code!r}")
        return statuses[code]

    return app
