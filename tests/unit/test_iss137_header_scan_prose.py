"""ISS-137: the Cassette secret scan failed on the English word "authorization" in a model's answer.

Found by: test_s4_ac1_committed_cassettes_hold_no_secrets_or_headers after the 2026-10-19 baseline: the
coder-template-02 reviewer wrote "Nothing in run_input indicates authorization, a backup, ...".
"""

import json
from pathlib import Path

from tests.unit.test_s4_gateway_modes import scan


def _write(tmp_path: Path, name: str, record: dict) -> Path:
    path = tmp_path / "cassettes" / name[:2] / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_iss137_header_names_in_prose_are_not_headers(tmp_path: Path) -> None:
    prose = _write(tmp_path, "ab01", {"key": "ab01", "response": "Nothing in run_input indicates authorization, a "
                                      "backup, or a scoped cleanup; the x-api-key setting is unrelated."})
    assert scan([prose]) == []


def test_iss137_header_shaped_names_are_still_caught(tmp_path: Path) -> None:
    for i, response in enumerate(['"authorization": "x"', "Authorization: Basic abc", "'x-api-key' = k",
                                  '"anthropic-beta": "b"', "X-Opencode-Session-Id:ses_1"]):
        path = _write(tmp_path, f"cd{i:02d}", {"key": "cd", "response": response})
        assert any("header" in p for p in scan([path])), response
