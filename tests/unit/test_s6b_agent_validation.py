"""S6b-AC2/AC3: an Agent's tools, Interaction Rules and model are checked against the platform registry."""

from typing import Any

from yuno.catalog import agent_problems
from yuno.domain.models import AgentSpec
from yuno.gateway.pricing import SELECTABLE_MODELS


def problems(**spec: Any) -> set[str]:
    return {p.element for p in agent_problems(AgentSpec(name="a", **spec))}


def test_s6b_ac3_a_known_configuration_has_no_problems() -> None:
    assert problems(tools=["query_declines", "propose_routing_change"], denied_tools=["query_declines"],
                    interaction_rules=[{"tool": "query_declines", "autonomous": True},
                                       {"tool": "propose_routing_change", "autonomous": False}]) == set()


def test_s6b_ac3_unknown_tools_are_named_by_position() -> None:
    assert problems(tools=["query_declines", "ghost"], denied_tools=["nope"]) == {"tools.1", "denied_tools.0"}


def test_s6b_ac3_submit_handoff_is_always_allowed_so_naming_it_is_not_an_error() -> None:
    assert problems(tools=["submit_handoff"], interaction_rules=[{"tool": "submit_handoff"}]) == set()


def test_s6b_ac3_unknown_or_legacy_model_is_refused() -> None:
    assert problems(model="gpt-4") == {"model"}
    assert problems(model="claude-sonnet-5") == {"model"}  # priced for old Runs, not selectable (K7)
    for model in SELECTABLE_MODELS:
        assert problems(model=model) == set()


def test_s6b_ac2_a_side_effecting_tool_can_never_be_autonomous() -> None:
    assert problems(tools=["propose_routing_change"],
                    interaction_rules=[{"tool": "propose_routing_change", "autonomous": True}]) == {"interaction_rules.0"}
    assert problems(interaction_rules=[{"tool": "ghost"}]) == {"interaction_rules.0"}


def test_s6b_catalog_does_not_import_the_mcp_server() -> None:
    import subprocess
    import sys

    code = "import sys, yuno.catalog; print('yuno.tools.server' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603
    assert out.stdout.strip() == "False"
