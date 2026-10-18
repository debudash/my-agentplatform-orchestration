"""S10 against the real OpenCode server: project-level Skills load, and only the attached ones."""

import uuid
from typing import Any

from sqlalchemy import delete

from tests.conftest import set_script, unique
from yuno.domain.models import AgentSpec
from yuno.runtime.opencode import OpenCodeRuntime, SkillFile, StepSpec

OPENCODE = "http://opencode:4096"


async def _load_in_opencode(attached: list[str], on_disk: list[str], load: list[str]) -> list[dict[str, Any]]:
    """Write a Step workspace by hand and have the scripted model call the built-in `skill` tool."""
    from yuno.db.models import GatewayScript
    from yuno.db.session import session_scope

    agent = AgentSpec(name=unique("s10-oc"), skills=attached)
    spec = StepSpec(step_id=str(uuid.uuid4()), agent=agent, system_prompt="Follow your Skills.", user_message="go",
                    timeout_seconds=60,
                    skills=[SkillFile(name=n, description=f"Procedure {n}: when to use it", body="1. Look.")
                            for n in on_disk])
    # No Step row exists for this session, so the gateway falls back to the `default` script.
    await set_script("default", [*({"tool": "skill", "input": {"name": n}} for n in load), {"text": "done"}])
    runtime = OpenCodeRuntime(OPENCODE)
    session = await runtime.create_session(spec)  # leases a runtime slot for this (row-less) Step id
    try:
        outcome = await runtime.prompt(session, spec, spec.user_message)
    finally:
        await runtime.release(session, uuid.UUID(spec.step_id), reusable=False)
        async with session_scope() as s:
            await s.execute(delete(GatewayScript).where(GatewayScript.key == "default"))
    return [c.model_dump() for c in outcome.skills]


# ISS-061 (found by: S10 check against the real OpenCode container) the skill tool always failed.
async def test_iss061_project_skill_loads_with_external_skills_disabled() -> None:
    name = unique("s10-load")
    [call] = await _load_in_opencode(attached=[name], on_disk=[name], load=[name])
    assert (call["skill"], call["status"]) == (name, "completed") and call["started_at"]


# ISS-062 (found by: S10 check against the real OpenCode container) a Skill not attached to the Agent loaded.
async def test_iss062_a_skill_on_disk_but_not_attached_is_refused() -> None:
    mine, other = unique("s10-mine"), unique("s10-other")
    calls = await _load_in_opencode(attached=[mine], on_disk=[mine, other], load=[other, mine])
    assert {c["skill"]: c["status"] for c in calls} == {other: "error", mine: "completed"}
