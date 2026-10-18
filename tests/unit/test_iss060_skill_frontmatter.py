"""ISS-060: a Skill description is written into SKILL.md frontmatter as valid YAML."""

from pathlib import Path

import pytest
import yaml

from yuno.domain.models import AgentSpec
from yuno.runtime import opencode
from yuno.runtime.opencode import SkillFile, StepSpec, write_workspace


# ISS-060 (found by: S10 unit test of the written SKILL.md) a description with ": " or " #" broke the frontmatter.
def test_iss060_skill_description_with_colon_survives_frontmatter(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencode, "WORKSPACE_ROOT", tmp_path)
    text = "Use when: declines spike # or a merchant complains"
    spec = StepSpec(step_id="s", agent=AgentSpec(name="A", skills=["triage"]), system_prompt="p", user_message="u",
                    timeout_seconds=10, skills=[SkillFile(name="triage", description=text, body="1. Look.")])
    skill_md = write_workspace(spec) / ".opencode" / "skills" / "triage" / "SKILL.md"
    front = yaml.safe_load(skill_md.read_text(encoding="utf-8").split("---\n")[1])
    assert front == {"name": "triage", "description": text}
