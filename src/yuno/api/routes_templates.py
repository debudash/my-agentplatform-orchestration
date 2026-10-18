"""Workflow Templates (S11): list them, and save one as a new Workflow. Sandboxed artifacts of a Run."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno import templates
from yuno.api import schemas
from yuno.api.app import _workflow_out, db
from yuno.api.identity import current_principal, require
from yuno.db.models import Artifact
from yuno.domain.models import ArtifactOut, InstantiateTemplate, Principal, Role, TemplateOut

router = APIRouter(tags=["workflows"])


@router.get("/templates", summary="Workflow Templates (seeds/workflows.yaml entries with `template:`)")
async def list_templates(session: AsyncSession = Depends(db, scope="function")) -> list[TemplateOut]:
    return await templates.describe(session)


@router.post("/templates/{name}/instantiate", status_code=201,
             summary="Save a copy of a template as a new Workflow, which can then be changed like any other")
async def instantiate_template(name: str, body: InstantiateTemplate,
                               session: AsyncSession = Depends(db, scope="function"),
                               principal: Principal = Depends(current_principal)) -> schemas.WorkflowOut:
    require(principal, Role.operator)
    return await _workflow_out(session, await templates.instantiate(session, name, body.name, principal.user))


def _artifact_out(a: Artifact, content: bool) -> ArtifactOut:
    return ArtifactOut(id=a.id, run_id=a.run_id, step_id=a.step_id, name=a.name, sha256=a.sha256, size=a.size,
                       status=a.status, released_path=a.released_path, released_at=a.released_at,
                       created_at=a.created_at, content=a.content if content else None)


@router.get("/runs/{run_id}/artifacts", tags=["runs"], summary="Files the Run's sandboxed Agents staged")
async def run_artifacts(run_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> list[ArtifactOut]:
    rows = (await session.execute(select(Artifact).where(Artifact.run_id == run_id)
                                  .order_by(Artifact.created_at))).scalars()
    return [_artifact_out(a, content=False) for a in rows]


@router.get("/artifacts/{artifact_id}", tags=["runs"],
            summary="One staged artifact with its content (model-written code: shown, never executed)")
async def get_artifact(artifact_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> ArtifactOut:
    artifact = await session.get(Artifact, artifact_id)
    if artifact is None:
        raise HTTPException(404, "unknown artifact")
    return _artifact_out(artifact, content=True)
