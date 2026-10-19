"""ISS-133: requests from different runtime slots got different Cassette keys, so a recording never replayed.

Found by: `make eval` after the 2026-10-19 live baseline recording: 45 Cassette misses (0 while recording),
reproduced without a key by `CASES=noise-01 make eval-roundtrip`.
"""

from yuno.gateway.cassettes import cassette_key


def _body(slot_dir: str, skill_name: str = "decline-triage-procedure") -> dict:
    skill = (f"<skill>\n    <name>{skill_name}</name>\n    <location>{slot_dir}/.opencode/skills/"
             f"{skill_name}/SKILL.md</location>\n  </skill>")
    return {"model": "claude-haiku-5-5", "system": [{"type": "text", "text": f"You are Analyst.\n{skill}"}],
            "messages": [{"role": "user", "content": "Anything wrong with declines right now?"}]}


def test_iss133_slot_directory_does_not_change_the_key() -> None:
    recorded = _body("/workspace/slots/d2959e560ec811a0/0-86e0fa9d")
    replayed = _body("/workspace/slots/d2959e560ec811a0/0-881b69cb")
    second_slot = _body("/workspace/slots/d2959e560ec811a0/1-0c4f2a7e")
    assert cassette_key(recorded) == cassette_key(replayed) == cassette_key(second_slot)
    # sandboxed slots are keyed by Step ID, so the config segment differs on every Run too
    assert (cassette_key(_body("/sandbox-workspace/slots/4b1d9e0a7c3f2e65/0-5d1e9b3c"))
            == cassette_key(_body("/sandbox-workspace/slots/e07a5c3d91b2f480/0-aa00ff11")))


def test_iss133_other_content_still_changes_the_key() -> None:
    recorded = _body("/workspace/slots/d2959e560ec811a0/0-86e0fa9d")
    other_skill = _body("/workspace/slots/d2959e560ec811a0/0-86e0fa9d", skill_name="coder-procedure")
    assert cassette_key(other_skill) != cassette_key(recorded)
