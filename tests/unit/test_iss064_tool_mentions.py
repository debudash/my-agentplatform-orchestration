"""ISS-064: the Tool-mention check can't be bypassed with the MCP prefix, case or backticks."""

import asyncio

from yuno.skills.checks import mentioned_tools
from yuno.tools.registry import PLATFORM_TOOLS


# ISS-064 (found by: S10 /code-review) `yuno_propose_routing_change` and case changes slipped past the check.
def test_iss064_prefixed_and_differently_cased_names_are_mentions() -> None:
    assert mentioned_tools("Then call yuno_propose_routing_change for each Merchant.") == ["propose_routing_change"]
    assert mentioned_tools("Use Propose_Routing_Change or QUERY_DECLINES.") == ["propose_routing_change",
                                                                               "query_declines"]
    assert mentioned_tools("Call `yuno_compute_stats` next.") == ["compute_stats"]


def test_iss064_one_word_tools_count_only_in_backticks() -> None:
    tools = ("remember", "query_declines")
    assert mentioned_tools("Remember to cite evidence.", tools) == []
    assert mentioned_tools("Then call `remember` with the finding.", tools) == ["remember"]
    assert mentioned_tools("Then call `yuno_remember`.", tools) == ["remember"]
    assert mentioned_tools("Call query_declines.", tools) == ["query_declines"]


def test_iss064_registry_is_exactly_the_mcp_tools() -> None:
    from yuno.tools.sandbox_server import sandbox_mcp
    from yuno.tools.server import mcp

    # S11: the sandbox's own MCP server (sandbox-tools) serves the sandboxed Tools; together they are the registry.
    served = {t.name for server in (mcp, sandbox_mcp) for t in asyncio.run(server.list_tools())}
    assert served == set(PLATFORM_TOOLS)
