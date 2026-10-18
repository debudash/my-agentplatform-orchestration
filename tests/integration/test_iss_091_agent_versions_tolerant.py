"""ISS-091: an Agent's version history must still load when an old version no longer validates.

Found by: S6b /code-review (GET /agents/{id}/versions validated every stored spec and answered 500).
"""

import uuid

import httpx
from sqlalchemy import update

from tests.conftest import create_agent, unique
from yuno.db.models import AgentVersion
from yuno.db.session import session_scope


async def test_iss_091_old_invalid_version_is_listed_raw_with_valid_false(api: httpx.AsyncClient) -> None:
    agent = await create_agent(api, name=unique("iss091"), role="v1")
    r = await api.put(f"/agents/{agent['id']}", json={**agent["spec"], "role": "v2"})
    assert r.status_code == 200, r.text
    # v1 as an older platform stored it: a field this AgentSpec no longer has.
    old = {**agent["spec"], "retired_field": True}
    async with session_scope() as s:
        await s.execute(update(AgentVersion).where(AgentVersion.agent_id == uuid.UUID(agent["id"]),
                                                   AgentVersion.version == 1).values(spec=old))

    r = await api.get(f"/agents/{agent['id']}/versions")
    assert r.status_code == 200, r.text
    versions = {v["version"]: v for v in r.json()}
    assert versions[2]["valid"] is True and versions[2]["spec"]["role"] == "v2"
    assert versions[1]["valid"] is False and versions[1]["spec"]["retired_field"] is True
    await api.delete(f"/agents/{agent['id']}")
