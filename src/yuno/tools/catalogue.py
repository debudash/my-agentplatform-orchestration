"""The platform tool catalogue, read from the MCP server's registered tools so it can't drift from them."""

from yuno.domain.models import SIDE_EFFECTING_TOOLS, ToolInfo
from yuno.tools.server import mcp

# Every Step may call it; it is never chosen in an allowlist (see tools.context.admit).
ALWAYS_AVAILABLE = frozenset({"submit_handoff"})


async def platform_tools() -> list[ToolInfo]:
    return [ToolInfo(name=t.name, description=t.description or "",
                     read_only=bool(t.annotations and t.annotations.read_only_hint),
                     side_effecting=t.name in SIDE_EFFECTING_TOOLS)
            for t in await mcp.list_tools() if t.name not in ALWAYS_AVAILABLE]
