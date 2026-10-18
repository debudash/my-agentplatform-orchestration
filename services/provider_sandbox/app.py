"""provider-sandbox: `GET /providers/{code}/status`, answered from a seed file.

The default seed is `status.json` next to this file. Eval cases plant their own incidents by pointing
`PROVIDER_STATUS_FILE` at another file of the same shape: `{"<code>": {"status": ..., "incidents": [...]}}`.
"""

import itertools
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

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


def create_app() -> FastAPI:
    statuses = load_statuses(Path(os.environ.get("PROVIDER_STATUS_FILE") or DEFAULT_SEED))
    app = FastAPI(title="Provider status sandbox", version="0.1.0")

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
