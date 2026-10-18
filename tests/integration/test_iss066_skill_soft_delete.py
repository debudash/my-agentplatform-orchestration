"""ISS-066: deleting a Skill keeps its versions, so Runs that used it stay reproducible."""

import uuid

import httpx
import pytest
from sqlalchemy import update

from tests.conftest import create_agent, unique
from tests.integration.test_s10_skills import TOOLS, _run_loading, create_skill


# ISS-066 (found by: S10 /code-review) a deleted Skill took its versions with it; a Run's pinned text was lost.
async def test_iss066_deleted_skill_keeps_versions_for_runs_that_used_it(api: httpx.AsyncClient) -> None:
    from yuno.db.models import Run
    from yuno.db.session import session_scope
    from yuno.domain.models import AgentSpec, StepFailure
    from yuno.skills.catalog import skills_for

    skill = await create_skill(api, "query_declines")
    agent = await create_agent(api, name=unique("iss066"), tools=TOOLS, skills=[skill["name"]])
    run, _ = await _run_loading(api, agent, skill["name"])
    assert run["skill_versions"] == {skill["name"]: 1}
    assert (await api.put(f"/agents/{agent['id']}", json={**agent["spec"], "skills": []})).status_code == 200
    assert (await api.delete(f"/skills/{skill['id']}")).status_code == 204

    assert skill["name"] not in {s["name"] for s in (await api.get("/skills")).json()}
    assert (await api.get(f"/skills/{skill['id']}")).status_code == 404
    assert [v["version"] for v in (await api.get(f"/skills/{skill['id']}/versions")).json()] == [1]
    refused = await api.post("/agents", json={"name": unique("iss066"), "tools": TOOLS, "skills": [skill["name"]]})
    assert refused.status_code == 422 and "unknown Skill" in refused.text

    # A later Step of the Run still gets the text it pinned.
    async with session_scope() as s:
        old_run = await s.get(Run, uuid.UUID(run["id"]))
    spec = AgentSpec.model_validate(agent["spec"])
    [file] = await skills_for(spec, old_run)
    assert file.version == 1 and "query_declines" in file.body

    # Saving the name again brings the Skill back with the next version number, never a second v1.
    again = await api.post("/skills", json={"name": skill["name"], "description": "back", "body": "1. `compute_stats`."})
    assert again.status_code == 201, again.text
    assert again.json()["id"] == skill["id"] and again.json()["version"] == 2

    # A pinned version that doesn't exist is a clear Step failure, not a crash.
    async with session_scope() as s:
        await s.execute(update(Run).where(Run.id == old_run.id).values(skill_versions={skill["name"]: 99}))
    async with session_scope() as s:
        old_run = await s.get(Run, old_run.id)
    with pytest.raises(StepFailure, match=f"{skill['name']} v99"):
        await skills_for(spec, old_run)
