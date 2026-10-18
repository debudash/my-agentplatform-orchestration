"""The names of every platform Tool (decision A13). Skills are checked against this list."""

# Exactly the Tools the MCP server registers (a unit test checks): a slice adding a Tool adds it here too.
PLATFORM_TOOLS: tuple[str, ...] = (
    "query_declines", "compute_stats", "get_provider_status", "propose_routing_change", "remember", "submit_handoff",
)
# Every Agent may finish its Step, so a Skill may always mention this one.
ALWAYS_ALLOWED = frozenset({"submit_handoff"})
