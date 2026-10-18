"""Skills: list, create, edit (each edit is a new version), delete, version history."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api import schemas
from yuno.api.app import db
from yuno.api.identity import current_principal, require
from yuno.db.models import Skill, SkillVersion
from yuno.domain.models import Principal, Role, SkillSpec
from yuno.skills import catalog

router = APIRouter(prefix="/skills", tags=["skills"])


async def _out(session: AsyncSession, skill: Skill) -> schemas.SkillOut:
    v = await catalog.current_version(session, skill)
    return schemas.SkillOut(id=skill.id, name=skill.name, version=v.version, description=v.description, body=v.body,
                            tools_mentioned=v.tools_mentioned,
                            attached_to=sorted(a.name for a in await catalog.attached_to(session, skill.name)),
                            updated_at=v.created_at)


async def _get(session: AsyncSession, skill_id: uuid.UUID, deleted_ok: bool = False) -> Skill:
    skill = await session.get(Skill, skill_id)
    if skill is None or (skill.deleted and not deleted_ok):
        raise HTTPException(404, "unknown Skill")
    return skill


@router.get("")
async def list_skills(session: AsyncSession = Depends(db, scope="function")) -> list[schemas.SkillOut]:
    rows = (await session.execute(select(Skill).where(Skill.deleted.is_(False)).order_by(Skill.name))).scalars().all()
    return [await _out(session, s) for s in rows]


@router.post("/validate", summary="The Tools a Skill mentions and the problems that would block saving it")
async def validate_skill(spec: SkillSpec, session: AsyncSession = Depends(db, scope="function")) -> schemas.SkillCheck:
    tools, problems = await catalog.check_skill(session, spec)
    found = [schemas.ValidationProblem(element=p.element, message=p.message) for p in problems]
    return schemas.SkillCheck(tools_mentioned=tools, problems=found)


@router.post("", status_code=201)
async def create_skill(spec: SkillSpec, session: AsyncSession = Depends(db, scope="function"),
                       principal: Principal = Depends(current_principal)) -> schemas.SkillOut:
    require(principal, Role.operator)
    return await _out(session, await catalog.save_skill(session, spec))


@router.get("/{skill_id}")
async def get_skill(skill_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> schemas.SkillOut:
    return await _out(session, await _get(session, skill_id))


@router.put("/{skill_id}")
async def update_skill(skill_id: uuid.UUID, spec: SkillSpec, session: AsyncSession = Depends(db, scope="function"),
                       principal: Principal = Depends(current_principal)) -> schemas.SkillOut:
    require(principal, Role.operator)
    return await _out(session, await catalog.save_skill(session, spec, skill_id))


@router.delete("/{skill_id}", status_code=204)
async def delete_skill(skill_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                       principal: Principal = Depends(current_principal)) -> None:
    require(principal, Role.operator)
    await catalog.delete_skill(session, skill_id)


@router.get("/{skill_id}/versions")
async def skill_versions(skill_id: uuid.UUID,
                         session: AsyncSession = Depends(db, scope="function")) -> list[schemas.SkillVersionOut]:
    await _get(session, skill_id, deleted_ok=True)  # a deleted Skill's versions still explain old Runs
    rows = (await session.execute(select(SkillVersion).where(SkillVersion.skill_id == skill_id)
                                  .order_by(desc(SkillVersion.version)))).scalars()
    return [schemas.SkillVersionOut.model_validate(v, from_attributes=True) for v in rows]
