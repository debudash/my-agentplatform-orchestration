"""Versioned Skills: save (every change is a new version), delete, and the worker's per-Step Skill files."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.catalog import CatalogError, agent_specs
from yuno.db.models import Run, Skill, SkillVersion
from yuno.db.session import session_scope
from yuno.domain.models import AgentSpec, SkillSpec, StepFailure
from yuno.orchestrator.validation import Problem
from yuno.runtime.opencode import SkillFile
from yuno.skills.checks import attachment_problems, mentioned_tools, spec_problems


async def current_version(session: AsyncSession, skill: Skill) -> SkillVersion:
    return (await session.execute(select(SkillVersion).where(
        SkillVersion.skill_id == skill.id, SkillVersion.version == skill.current_version))).scalar_one()


async def attached_to(session: AsyncSession, name: str) -> list[AgentSpec]:
    return [a for a in (await agent_specs(session)).values() if name in a.skills]


async def check_skill(session: AsyncSession, spec: SkillSpec) -> tuple[list[str], list[Problem]]:
    """The Tools a Skill mentions, and why it can't be saved: script content, or a Tool an attached Agent lacks."""
    problems = spec_problems(spec)
    tools = mentioned_tools(spec.body)
    for agent in await attached_to(session, spec.name):  # an edit must stay possible for every Agent using it
        problems += attachment_problems(agent, {spec.name: tools})
    return tools, problems


async def save_skill(session: AsyncSession, spec: SkillSpec, skill_id: uuid.UUID | None = None) -> Skill:
    tools, problems = await check_skill(session, spec)
    if problems:
        raise CatalogError("skill is invalid", problems, status=422)
    if skill_id is None:
        existing = (await session.execute(select(Skill).where(Skill.name == spec.name)
                                          .with_for_update())).scalar_one_or_none()
        if existing and not existing.deleted:
            raise CatalogError(f"a Skill named {spec.name!r} already exists", status=409)
        # Saving a deleted Skill's name brings it back with the next version: a name and version never mean two texts.
        skill = existing or Skill(name=spec.name, current_version=0)
        skill.deleted = False
        session.add(skill)
        await session.flush()
    else:
        skill = await session.get(Skill, skill_id, with_for_update=True)
        if skill is None or skill.deleted:
            raise CatalogError("unknown Skill", status=404)
        if spec.name != skill.name:
            raise CatalogError("renaming a Skill is not supported; create a new one", status=400)
    skill.current_version += 1
    session.add(SkillVersion(skill_id=skill.id, version=skill.current_version, description=spec.description,
                             body=spec.body, tools_mentioned=tools))
    await session.flush()
    return skill


async def delete_skill(session: AsyncSession, skill_id: uuid.UUID) -> None:
    skill = await session.get(Skill, skill_id, with_for_update=True)
    if skill is None or skill.deleted:
        raise CatalogError("unknown Skill", status=404)
    users = sorted(a.name for a in await attached_to(session, skill.name))
    if users:
        raise CatalogError(f"Skill {skill.name!r} is attached to Agents: {', '.join(users)}", status=409,
                           problems=[Problem(f"skill:{skill.name}", f"detach it from {u} first") for u in users])
    # ISS-066: deleting removed the versions too, so a Run's {name: version} pointed at nothing and its later
    # Steps crashed. The Skill is only marked deleted (hidden, not attachable); its versions stay for the Runs.
    skill.deleted = True


async def skills_for(agent: AgentSpec, run: Run) -> list[SkillFile]:
    """The Agent's Skills for one Step. The first Step to use a Skill pins its version for the whole Run."""
    if not agent.skills:
        return []
    files = []
    async with session_scope() as s:
        locked = await s.get(Run, run.id, with_for_update=True)
        pinned = dict(locked.skill_versions or {})
        for name in agent.skills:
            skill = (await s.execute(select(Skill).where(Skill.name == name))).scalar_one_or_none()
            version = pinned.get(name, skill.current_version if skill else None)
            row = skill and (await s.execute(select(SkillVersion).where(
                SkillVersion.skill_id == skill.id, SkillVersion.version == version))).scalar_one_or_none()
            if not row:
                raise StepFailure(f"Skill {name} v{version} no longer exists")
            pinned[name] = version
            files.append(SkillFile(name=name, description=row.description, body=row.body, version=version))
        locked.skill_versions = pinned
    return files
