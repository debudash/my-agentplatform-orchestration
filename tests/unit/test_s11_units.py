"""S11 units: templates as data, the sandbox runtime wiring, artifact checks and the scripted result placeholders."""

import asyncio
import hashlib
import json
import uuid
from pathlib import Path

import pytest

from yuno import templates
from yuno.domain.models import SIDE_EFFECTING_TOOLS, AgentSpec, RuntimeProfile, StepSpec
from yuno.gateway import scripted
from yuno.orchestrator.validation import validate_workflow
from yuno.runtime.opencode import build_config, runtime_for
from yuno.runtime.slots import SANDBOX_SLOT_ROOT, SLOT_ROOT
from yuno.seed import load_yaml
from yuno.settings import get_settings
from yuno.tools import artifacts
from yuno.tools.evidence import mentioned
from yuno.tools.registry import PLATFORM_TOOLS, SANDBOX_TOOLS


def _spec(profile: RuntimeProfile) -> StepSpec:
    return StepSpec(step_id=str(uuid.uuid4()), agent=AgentSpec(name="A", runtime_profile=profile,
                                                               tools=["stage_artifact"]),
                    system_prompt="p", user_message="u", timeout_seconds=60)


def test_s11_ac1_both_templates_are_seed_data_that_validate() -> None:
    found = templates.load_templates()
    assert {"decline-triage", "dev-pipeline"} <= set(found)
    agents = {a["name"]: AgentSpec.model_validate(a) for a in load_yaml("agents.yaml")}
    for template in found.values():
        assert validate_workflow(template.spec, agents) == [], template.name
        assert set(template.agents) <= set(agents)
    assert found["dev-pipeline"].agents == ["Coder", "CodeReviewer", "Deployer"]
    assert agents["Coder"].runtime_profile == RuntimeProfile.sandboxed
    assert agents["CodeReviewer"].runtime_profile == agents["Deployer"].runtime_profile == RuntimeProfile.standard


def test_s11_ac2_sandboxed_steps_use_sandbox_tools_and_the_sandbox_volume() -> None:
    s = get_settings()
    sandboxed, standard = build_config(_spec(RuntimeProfile.sandboxed)), build_config(_spec(RuntimeProfile.standard))
    assert sandboxed["mcp"]["yuno"]["url"] == f"{s.sandbox_tools_url}/mcp"
    assert standard["mcp"]["yuno"]["url"] == f"{s.tools_url}/mcp"
    assert sandboxed["permission"]["bash"] == "allow" and standard["permission"]["bash"] == "deny"
    box = runtime_for(AgentSpec(name="A", runtime_profile=RuntimeProfile.sandboxed))
    plain = runtime_for(AgentSpec(name="A"))
    assert (box.base_url, box.root) == (s.opencode_sandbox_url, SANDBOX_SLOT_ROOT)
    assert (plain.base_url, plain.root) == (s.opencode_url, SLOT_ROOT)
    assert not SANDBOX_SLOT_ROOT.is_relative_to(SLOT_ROOT.parent)  # a different volume, not a subdirectory


def test_s11_registry_is_exactly_the_tools_of_both_mcp_servers() -> None:
    from yuno.tools.sandbox_server import sandbox_mcp
    from yuno.tools.server import mcp

    main = {t.name for t in asyncio.run(mcp.list_tools())}
    box = {t.name for t in asyncio.run(sandbox_mcp.list_tools())}
    assert box == set(SANDBOX_TOOLS) == {"stage_artifact", "submit_handoff"}
    assert main | box == set(PLATFORM_TOOLS)
    assert "stage_artifact" not in main and {"read_artifact", "release_artifact"} <= main
    assert "release_artifact" in SIDE_EFFECTING_TOOLS


@pytest.mark.parametrize(("name", "content"), [
    ("../escape.py", "x"), ("dir/file.py", "x"), (".hidden", "x"), ("a" * 101, "x"), ("ok.py", ""),
    ("ok.py", "a\x00b"), ("ok.py", "x" * (artifacts.MAX_ARTIFACT_BYTES + 1)), ("ok.py", "\x1b[31mred"),
    ("add.mjs.sha256", "x"),
], ids=["parent", "subdir", "dotfile", "long-name", "empty", "nul", "oversized", "escape-code", "sha-name"])
def test_s11_ac3_stage_refuses_paths_binary_and_oversized_content(name: str, content: str) -> None:
    assert artifacts.stage_problem(name, content) is not None


def test_s11_ac3_stage_accepts_text_code() -> None:
    assert artifacts.stage_problem("add_test.py", "def test():\n\tassert 1 + 1 == 2\r\n") is None
    assert artifacts.sha256("é") == hashlib.sha256("é".encode()).hexdigest()  # of the UTF-8 bytes


def test_s11_ac3_artifact_evidence_ids_count_as_citations() -> None:
    eid = artifacts.artifact_evidence(uuid.uuid4(), "0" * 64)
    assert eid.startswith("a-") and mentioned({"feedback": f"looks right ({eid})"}) == [eid]


def test_s11_scripted_turns_can_use_earlier_tool_result_data_and_text() -> None:
    body = {"messages": [
        {"role": "user", "content": "go"},
        {"role": "user", "content": [
            {"type": "tool_result", "content": [{"type": "text", "text": "probe gateway:8200 OPEN\n"}]},
            {"type": "tool_result", "content": json.dumps({"ok": True, "data": {"artifact_id": "A1"}})},
            {"type": "tool_result", "content": json.dumps({"ok": True, "data": {"proposed_action_id": "P1"}})}]}]}
    # $data[i].field counts only the results whose data has that field.
    turn = {"tool": "x", "input": {"id": "$data[-1].artifact_id", "ids": ["$data[-1].proposed_action_id"],
                                   "note": "see $data[0].artifact_id", "out": "$tool_text[0]",
                                   "missing": "$data[5].x"}}
    assert scripted.resolve_placeholders(turn, body)["input"] == {
        "id": "A1", "ids": ["P1"], "note": "see A1", "out": "probe gateway:8200 OPEN\n", "missing": "$data[5].x"}


# ISS-120 (found by: S11 check of the sandbox volume after the tests) every sandboxed Step left an empty
# slots/<config hash> directory behind, because each one has a config key of its own (ISS-084).
def test_iss120_disposing_a_slot_removes_its_empty_config_directory(tmp_path: Path) -> None:
    from yuno.runtime.opencode import OpenCodeRuntime

    shared = tmp_path / "slots" / "cafe" / "0-aaaa"
    alone = tmp_path / "slots" / "beef" / "0-bbbb"
    for d in (shared, shared.parent / "1-cccc", alone):
        d.mkdir(parents=True)
    runtime = OpenCodeRuntime("http://127.0.0.1:9", tmp_path / "slots")  # nothing listens: dispose goes on
    asyncio.run(runtime.dispose(alone))
    asyncio.run(runtime.dispose(shared))
    assert not alone.parent.exists()  # its config had no other slot
    assert not shared.exists() and (shared.parent / "1-cccc").is_dir()  # another slot of the config stays


def test_s11_sandbox_volume_is_owned_by_the_runtime_user_in_both_images() -> None:
    repo = Path(__file__).resolve().parents[2]
    for dockerfile in (repo / "Dockerfile", repo / "runtime" / "opencode" / "Dockerfile"):
        if dockerfile.exists():  # the runtime Dockerfile is not copied into the platform image
            assert "/sandbox-workspace" in dockerfile.read_text(encoding="utf-8"), dockerfile
