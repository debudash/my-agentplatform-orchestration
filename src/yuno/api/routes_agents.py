"""What the Agent editor chooses from: the platform Tools and the selectable models."""

from fastapi import APIRouter

from yuno.api import schemas
from yuno.domain.models import SIDE_EFFECTING_TOOLS, RuntimeProfile, ToolInfo
from yuno.gateway.pricing import PRICE_TABLE_VERSION, PRICES, SELECTABLE_MODELS
from yuno.tools.registry import ALWAYS_ALLOWED, PLATFORM_TOOLS

router = APIRouter(tags=["agents"])


@router.get("/tools", summary="Tools an Agent's allowlist may name; side-effecting ones always need approval")
async def list_tools() -> list[ToolInfo]:
    from yuno.tools.sandbox_server import sandbox_mcp
    from yuno.tools.server import mcp  # descriptions and read-only hints only; the registry is the list

    # S11: each Tool is served to one runtime profile (submit_handoff, by both servers, is not listed).
    registered = {t.name: (t, RuntimeProfile.standard) for t in await mcp.list_tools()}
    registered |= {t.name: (t, RuntimeProfile.sandboxed) for t in await sandbox_mcp.list_tools()
                   if t.name not in ALWAYS_ALLOWED}
    out = []
    for name in PLATFORM_TOOLS:
        if name in ALWAYS_ALLOWED:
            continue
        tool, profile = registered[name]
        out.append(ToolInfo(name=name, description=tool.description or "",
                            read_only=bool(tool.annotations and tool.annotations.read_only_hint),
                            side_effecting=name in SIDE_EFFECTING_TOOLS, runtime_profile=profile))
    return out


@router.get("/models", summary="Models an Agent may choose (decision K7), with prices from the versioned table")
async def list_models() -> schemas.ModelsOut:
    return schemas.ModelsOut(price_table_version=PRICE_TABLE_VERSION, models=[
        schemas.ModelInfo(name=name, input_usd_per_mtok=PRICES[name].input, output_usd_per_mtok=PRICES[name].output)
        for name in SELECTABLE_MODELS])
