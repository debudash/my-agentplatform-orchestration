"""The names of every platform Tool (decision A13). Skills are checked against this list."""

# Exactly the Tools the MCP servers register (a unit test checks): a slice adding a Tool adds it here too.
PLATFORM_TOOLS: tuple[str, ...] = (
    "query_declines", "compute_stats", "get_provider_status", "propose_routing_change", "remember", "submit_handoff",
    "read_artifact", "release_artifact", "stage_artifact",
)
# Every Agent may finish its Step, so a Skill may always mention this one.
ALWAYS_ALLOWED = frozenset({"submit_handoff"})
# S11: the Tools sandbox-tools serves, the only ones a sandboxed Agent reaches (A16, A26). The tools server serves
# the rest, to standard Agents only.
SANDBOX_TOOLS: tuple[str, ...] = ("stage_artifact", "submit_handoff")
