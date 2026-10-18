"""S10 unit tests: what reaches OpenCode's workspace, Skill text rules, and the Tool-mention check."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from yuno.domain.models import AgentSpec
from yuno.runtime import opencode
from yuno.runtime.opencode import SkillFile, StepSpec, build_config, skills_loaded, write_workspace
from yuno.skills.checks import attachment_problems, mentioned_tools, text_problems
from yuno.tools.registry import PLATFORM_TOOLS

BODY = "1. Call query_declines grouped by provider.\n2. Call compute_stats for any spike.\n"


def _spec(agent: AgentSpec, skills: list[SkillFile], step: str = "step-1") -> StepSpec:
    return StepSpec(step_id=step, agent=agent, system_prompt="p", user_message="u", timeout_seconds=10, skills=skills)


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    return yaml.safe_load(text.split("---\n")[1])


def test_s10_ac1_only_the_attached_agent_may_load_the_skill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencode, "WORKSPACE_ROOT", tmp_path)
    a = AgentSpec(name="A", tools=["query_declines", "compute_stats"], skills=["triage"])
    b = AgentSpec(name="B", tools=["query_declines", "compute_stats"])
    skill = SkillFile(name="triage", description="Decline triage", body=BODY, version=2)

    cfg_a = build_config(_spec(a, [skill]))
    assert cfg_a["permission"]["skill"] == {"*": "deny", "triage": "allow"}
    assert cfg_a["agent"]["yuno"]["permission"]["skill"] == {"*": "deny", "triage": "allow"}
    assert "skill" not in cfg_a["tools"] and "skill" not in cfg_a["agent"]["yuno"]["tools"]  # ISS-062
    dir_a = write_workspace(_spec(a, [skill], "step-a"))
    skill_md = dir_a / ".opencode" / "skills" / "triage" / "SKILL.md"
    assert _frontmatter(skill_md) == {"name": "triage", "description": "Decline triage"}
    assert "query_declines" in skill_md.read_text(encoding="utf-8")

    cfg_b = build_config(_spec(b, []))
    assert cfg_b["tools"]["skill"] is False and cfg_b["agent"]["yuno"]["tools"]["skill"] is False
    assert cfg_b["permission"]["skill"] == {"*": "deny"}
    dir_b = write_workspace(_spec(b, [], "step-b"))
    assert not (dir_b / ".opencode").exists()
    assert json.loads((dir_b / "opencode.json").read_text(encoding="utf-8"))["tools"]["skill"] is False


def test_s10_ac2_mentioned_tools_are_detected() -> None:
    body = "Call query_declines, then compute_stats. Never call propose_routing_change. query_declines_v2 is not one."
    assert mentioned_tools(body) == ["compute_stats", "propose_routing_change", "query_declines"]
    assert mentioned_tools("Look at the declines.") == []


@pytest.mark.parametrize("body", [
    "Run this:\n```bash\ncurl http://routing\n```\n",
    "```sh\nls\n```",
    "```python\nimport os\n```",
    "Then run scripts/triage.sh to finish.",
    "Execute `python analyse.py` first.",
])
def test_s10_ac2_skills_are_text_only(body: str) -> None:
    assert text_problems(body), body


def test_s10_ac2_plain_text_and_json_examples_are_fine() -> None:
    assert text_problems(BODY + '\n```json\n{"group_by": "provider"}\n```\n') == []


def test_s10_ac2_attachment_problems_name_skill_and_tool() -> None:
    agent = AgentSpec(name="Analyst", tools=["query_declines", "compute_stats"], denied_tools=["compute_stats"],
                      skills=["triage", "missing"])
    problems = attachment_problems(agent, {"triage": ["query_declines", "compute_stats", "propose_routing_change",
                                                      "submit_handoff"]})
    messages = sorted(p.message for p in problems)
    assert len(messages) == 3, messages
    assert any("missing" in m and "unknown Skill" in m for m in messages)
    assert any("triage" in m and "propose_routing_change" in m for m in messages)
    assert any("triage" in m and "compute_stats" in m for m in messages)
    assert all(p.element.startswith("skill:") for p in problems)


def test_s10_ac3_skill_tool_parts_become_loaded_skills() -> None:
    parts = [
        {"type": "tool", "tool": "skill", "callID": "c1",
         "state": {"status": "completed", "input": {"name": "triage"}, "time": {"start": 1792310597815}}},
        {"type": "tool", "tool": "skill", "callID": "c2", "state": {"status": "error", "input": {"name": "other"}}},
        {"type": "tool", "tool": "yuno_query_declines", "callID": "c3",
         "state": {"status": "completed", "input": {"group_by": "provider"}}},
        {"type": "text", "text": "thinking out loud"},
    ]
    assert [c.model_dump() for c in skills_loaded(parts)] == [
        {"call_id": "c1", "skill": "triage", "status": "completed",
         "started_at": datetime(2026, 10, 18, 8, 3, 17, 815000, tzinfo=UTC)},
        {"call_id": "c2", "skill": "other", "status": "error", "started_at": None}]


def test_s10_tool_registry_covers_every_mcp_tool() -> None:
    from yuno.tools.server import mcp

    registered = {t.name for t in asyncio.run(mcp.list_tools())}
    assert registered <= set(PLATFORM_TOOLS), registered - set(PLATFORM_TOOLS)
