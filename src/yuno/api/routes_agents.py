"""What the Agent editor chooses from: the platform tool catalogue and the priced models."""

from fastapi import APIRouter

from yuno.api import schemas
from yuno.domain.models import ToolInfo
from yuno.gateway.pricing import PRICE_TABLE_VERSION, PRICES
from yuno.tools.catalogue import platform_tools

router = APIRouter(tags=["agents"])


@router.get("/tools", summary="Tools an Agent's allowlist may name; side-effecting ones always need approval")
async def list_tools() -> list[ToolInfo]:
    return await platform_tools()


@router.get("/models", summary="Models an Agent may use, with prices from the versioned price table")
async def list_models() -> schemas.ModelsOut:
    return schemas.ModelsOut(price_table_version=PRICE_TABLE_VERSION, models=[
        schemas.ModelInfo(name=name, input_usd_per_mtok=p.input, output_usd_per_mtok=p.output)
        for name, p in PRICES.items()])
