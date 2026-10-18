"""Shared fixtures. Integration tests run inside the compose `test` service against the isolated stack."""

import asyncio
import os
import uuid
from typing import Any

import httpx
import pytest

API = os.environ.get("YUNO_TEST_API", "http://api:8000")
TERMINAL = {"completed", "failed", "rejected", "cancelled", "limit_exceeded", "approval_expired"}


def pytest_collection_modifyitems(config, items):  # noqa: ANN001
    for item in items:
        if "integration" in str(item.fspath):
            item.add_marker(pytest.mark.integration)


@pytest.fixture
async def api() -> httpx.AsyncClient:
    async with httpx.AsyncClient(base_url=API, timeout=30.0, headers={"X-User": "ana"}) as client:
        yield client


@pytest.fixture
async def db():
    from yuno.db.session import session_scope

    async with session_scope() as session:
        yield session


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


async def set_script(key: str, turns: list[dict[str, Any]]) -> None:
    """Script the model for an agent (`agent:<name>`), run (`run:<id>`) or step (`step:<id>`)."""
    from sqlalchemy.dialects.postgresql import insert

    from yuno.db.models import GatewayScript
    from yuno.db.session import session_scope

    async with session_scope() as s:
        stmt = insert(GatewayScript).values(key=key, turns=turns)
        await s.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"turns": turns}))


async def create_agent(api: httpx.AsyncClient, **spec: Any) -> dict[str, Any]:
    spec.setdefault("name", unique("agent"))
    r = await api.post("/agents", json=spec)
    assert r.status_code == 201, r.text
    return r.json()


async def wait_for_run(api: httpx.AsyncClient, run_id: str, timeout: float = 90.0,
                       statuses: set[str] | None = None) -> dict[str, Any]:
    statuses = statuses or TERMINAL
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        r = await api.get(f"/runs/{run_id}")
        r.raise_for_status()
        run = r.json()
        if run["status"] in statuses:
            return run
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"run {run_id} still {run['status']} after {timeout}s")
        await asyncio.sleep(0.5)
