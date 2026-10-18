"""What the Workflow builder reads besides the Workflow itself: built-in Output Contracts and version history."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api import schemas
from yuno.api.app import db
from yuno.db.models import Workflow, WorkflowVersion
from yuno.domain.models import BUILTIN_CONTRACTS, OutputContract, WorkflowSpec

router = APIRouter(tags=["workflows"])


@router.get("/contracts", summary="Built-in Output Contracts")
async def list_contracts() -> list[OutputContract]:
    return list(BUILTIN_CONTRACTS.values())


@router.get("/workflows/{workflow_id}/versions")
async def workflow_versions(workflow_id: uuid.UUID,
                            session: AsyncSession = Depends(db, scope="function")) -> list[schemas.WorkflowVersionOut]:
    if await session.get(Workflow, workflow_id) is None:
        raise HTTPException(404, "unknown Workflow")
    rows = (await session.execute(select(WorkflowVersion).where(WorkflowVersion.workflow_id == workflow_id)
                                  .order_by(desc(WorkflowVersion.version)))).scalars()
    return [schemas.WorkflowVersionOut(id=v.id, version=v.version, created_by=v.created_by, created_at=v.created_at,
                                       spec=WorkflowSpec.model_validate(v.spec)) for v in rows]
