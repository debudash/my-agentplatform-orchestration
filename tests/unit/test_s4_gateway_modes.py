"""S4: Cassette keys, gateway mode selection, the spend ledger, and secret-free Cassettes, reports and fixtures."""

import json
import re
from pathlib import Path

import pytest

from yuno.gateway.cassettes import cassette_key
from yuno.gateway.spend import SpendLedger
from yuno.observability.logging import redact
from yuno.settings import Settings

ROOT = Path(__file__).parents[2]
FIXTURE = (ROOT / "tests" / "fixtures" / "opencode_request.json").read_text(encoding="utf-8")


def _machine(step_id: str, run_id: str, session: str, date: str, ts: str, platform: str, tool: str) -> dict:
    text = (FIXTURE.replace("{{STEP_ID}}", step_id).replace("{{RUN_ID}}", run_id).replace("{{SESSION}}", session)
            .replace("{{DATE}}", date).replace("{{TS}}", ts).replace("{{PLATFORM}}", platform)
            .replace("{{TOOL}}", tool))
    return json.loads(text)


LAPTOP = _machine("0b7e6c1a-2f3d-4e5f-8a9b-0c1d2e3f4a5b", "11111111-2222-4333-8444-555555555555",
                  "ses_7Hq2LmN9xYz", "Sat Oct 18 2026", "2026-10-18T09:12:44.120Z", "linux", "01AbCdEfGhIjKlMn")
CI_BOX = _machine("f4e3d2c1-b0a9-4876-9543-210fedcba987", "99999999-8888-4777-8666-555555555555",
                  "ses_Zz81Kp0aQw", "Mon Nov 02 2026", "2026-11-02T23:59:01+00:00", "darwin", "9f8e7d6c5b4a3210")


def test_s4_ac4_opencode_request_keys_match_across_machines() -> None:
    """Different Step workspace, Run, Session and tool-use IDs, date, clock and platform: one Cassette key."""
    assert LAPTOP != CI_BOX
    assert cassette_key(LAPTOP) == cassette_key(CI_BOX)


def test_s4_ac4_keys_need_no_seeded_ids() -> None:
    """Runs mint fresh UUIDs; keys don't depend on them, so no seeded-ID mode is needed (ADR 0004)."""
    runs = [_machine(step, run, "ses_" + step[:6], "Sat Oct 18 2026", "2026-10-15T14:30:00+00:00", "linux", tool)
            for step, run, tool in [("aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000001",
                                     "AAAA"),
                                    ("aaaaaaaa-0000-4000-8000-000000000002", "bbbbbbbb-0000-4000-8000-000000000002",
                                     "BBBB")]]
    assert len({cassette_key(r) for r in runs}) == 1


def test_s4_ac4_tool_ids_are_numbered_so_pairing_still_counts() -> None:
    def body(first: str, second: str, answers: tuple[str, str]) -> dict:
        calls = [{"type": "tool_use", "id": first, "name": "a", "input": {}},
                 {"type": "tool_use", "id": second, "name": "b", "input": {}}]
        results = [{"type": "tool_result", "tool_use_id": first, "content": answers[0]},
                   {"type": "tool_result", "tool_use_id": second, "content": answers[1]}]
        return {"model": "m", "messages": [{"role": "assistant", "content": calls},
                                           {"role": "user", "content": results}]}
    assert cassette_key(body("toolu_x1", "toolu_x2", ("A", "B"))) == cassette_key(body("toolu_y7", "toolu_y8", ("A", "B")))
    assert cassette_key(body("toolu_x1", "toolu_x2", ("A", "B"))) != cassette_key(body("toolu_x1", "toolu_x2", ("B", "A")))


def test_s4_ac4_content_changes_still_change_the_key() -> None:
    """Normalisation removes only volatile content: a different tool result or prompt is a new key."""
    other_result = json.loads(json.dumps(LAPTOP).replace("0.3213", "0.0412"))
    other_prompt = json.loads(json.dumps(LAPTOP).replace("Why are declines up?", "Is PRV_C healthy?"))
    assert cassette_key(other_result) != cassette_key(LAPTOP)
    assert cassette_key(other_prompt) != cassette_key(LAPTOP)
    assert cassette_key({**LAPTOP, "model": "claude-sonnet-5-5"}) != cassette_key(LAPTOP)


@pytest.mark.parametrize(("mode", "key", "expected"), [
    ("auto", "", "replay"),
    ("auto", '""', "replay"),
    ("auto", "  ", "replay"),
    ("auto", "sk-ant-api03-test-not-a-real-key-000", "live"),
    ("replay", "sk-ant-api03-test-not-a-real-key-000", "replay"),
    ("scripted", "sk-ant-api03-test-not-a-real-key-000", "scripted"),
    ("live", "", "live"),
])
def test_s4_ac5_gateway_mode_follows_the_key_unless_set(mode: str, key: str, expected: str) -> None:
    s = Settings(_env_file=None, gateway_mode=mode, anthropic_api_key=key)
    assert s.effective_gateway_mode == expected


def test_s4_ac5_default_settings_without_a_key_replay() -> None:
    s = Settings(_env_file=None, gateway_mode="auto", anthropic_api_key="")
    assert s.gateway_mode == "auto" and s.effective_gateway_mode == "replay"


def test_s4_spend_ledger_adds_per_utc_day(tmp_path: Path) -> None:
    ledger = SpendLedger(tmp_path / "spend")
    assert ledger.spent("2026-10-18") == 0.0
    ledger.add(0.25, "2026-10-18")
    ledger.add(0.5, "2026-10-18")
    ledger.add(9.0, "2026-10-19")
    assert ledger.spent("2026-10-18") == pytest.approx(0.75)
    assert SpendLedger(tmp_path / "spend").spent("2026-10-19") == pytest.approx(9.0)  # survives a new process


# ---------------------------------------------------------------- secret scan

_HEADERS = ("x-api-key", "authorization", "anthropic-beta", "x-opencode-session-id")


def scan(paths: list[Path]) -> list[str]:
    """Problems in files that are committed or published: secret-shaped values, header names, stored headers."""
    problems = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        # ISS-139: streamed chunks split a UUID ("02 91474817-9387" | "-4a1c-...") into a card-number shape. A
        # Cassette's assembled `message` holds the same output whole, so secret shapes are checked there instead
        # of in the raw stream, which also catches a secret split across chunks.
        record = json.loads(text) if path.suffix == ".json" and "cassettes" in path.parts else {}
        checked = json.dumps({k: v for k, v in record.items() if k != "response"}) if "message" in record else text
        if redact(checked) != checked:
            problems.append(f"{path}: secret-shaped value")
        # ISS-137: any mention of a header name failed the scan, including a model's English ("indicates
        # authorization, a backup"). A header is a name used as a key, followed by ':' or '='; that still catches
        # stored headers and JSON keys (escaped or not), and the redactor above already flags "authorization: <value>".
        problems += [f"{path}: {h} header" for h in _HEADERS if re.search(rf"(?i){h}[\\\"']*\s*[:=]", text)]
        if path.suffix == ".json" and "cassettes" in path.parts:
            record = json.loads(text)
            problems += [f"{path}: stores {k}" for k in ("headers", "request_headers") if k in record]
    return problems


def _files(root: Path, pattern: str = "*") -> list[Path]:
    return [p for p in root.rglob(pattern) if p.is_file() and p.name != ".gitkeep"]


def test_s4_ac1_secret_scan_catches_a_planted_key(tmp_path: Path) -> None:
    planted = tmp_path / "cassettes" / "ab" / "ab12.json"
    planted.parent.mkdir(parents=True)
    planted.write_text(json.dumps({"key": "ab12", "response": "ok sk-ant-api03-PLANTEDfakeKEY0000000000",
                                   "headers": {"x-api-key": "x"}}), encoding="utf-8")
    clean = tmp_path / "cassettes" / "cd" / "cd34.json"
    clean.parent.mkdir(parents=True)
    clean.write_text(json.dumps({"key": "cd34", "response": "event: message_stop"}), encoding="utf-8")
    problems = scan([planted, clean])
    assert any("secret-shaped" in p for p in problems)
    assert any("x-api-key header" in p for p in problems) and any("stores headers" in p for p in problems)
    assert not [p for p in problems if "cd34" in p]


def test_s4_ac1_fixtures_and_reports_hold_no_secrets() -> None:
    fixtures = _files(ROOT / "tests" / "fixtures")
    assert fixtures, "tests/fixtures should hold the OpenCode request fixture"
    assert scan(fixtures + _files(ROOT / "evals" / "reports")) == []


def test_s4_ac1_committed_cassettes_hold_no_secrets_or_headers() -> None:
    cassettes = _files(ROOT / "evals" / "cassettes", "*.json")
    if not cassettes:
        pytest.skip("no Cassettes committed yet (record them with make eval-record)")
    assert scan(cassettes) == []
