"""S4: Cassette keys, gateway mode selection, and secret-free Cassettes and fixtures."""

import json
from pathlib import Path

import pytest

from yuno.gateway.cassettes import cassette_key
from yuno.observability.logging import redact
from yuno.settings import Settings

ROOT = Path(__file__).parents[2]
FIXTURE = (ROOT / "tests" / "fixtures" / "opencode_request.json").read_text(encoding="utf-8")


def _machine(step_id: str, run_id: str, session: str, date: str, ts: str, platform: str) -> dict:
    text = (FIXTURE.replace("{{STEP_ID}}", step_id).replace("{{RUN_ID}}", run_id).replace("{{SESSION}}", session)
            .replace("{{DATE}}", date).replace("{{TS}}", ts).replace("{{PLATFORM}}", platform))
    return json.loads(text)


LAPTOP = _machine("0b7e6c1a-2f3d-4e5f-8a9b-0c1d2e3f4a5b", "11111111-2222-4333-8444-555555555555",
                  "ses_7Hq2LmN9xYz", "Sat Oct 18 2026", "2026-10-18T09:12:44.120Z", "linux")
CI_BOX = _machine("f4e3d2c1-b0a9-4876-9543-210fedcba987", "99999999-8888-4777-8666-555555555555",
                  "ses_Zz81Kp0aQw", "Mon Nov 02 2026", "2026-11-02T23:59:01+00:00", "darwin")


def test_s4_ac4_opencode_request_keys_match_across_machines() -> None:
    """Different Step workspace, Run and Session IDs, date, clock and platform: one Cassette key."""
    assert LAPTOP != CI_BOX
    assert cassette_key(LAPTOP) == cassette_key(CI_BOX)


def test_s4_ac4_key_stable_across_runs_with_eval_mode_settings() -> None:
    """Eval mode seeds the data and freezes the data clock; the IDs a Run mints are scrubbed from keys."""
    s = Settings(_env_file=None, eval_mode=True)
    assert s.frozen_clock.startswith("2026-")
    runs = [_machine(step, run, "ses_" + step[:6], "Sat Oct 18 2026", s.frozen_clock, "linux")
            for step, run in [("aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000001"),
                              ("aaaaaaaa-0000-4000-8000-000000000002", "bbbbbbbb-0000-4000-8000-000000000002")]]
    assert len({cassette_key(r) for r in runs}) == 1


def test_s4_ac4_content_changes_still_change_the_key() -> None:
    """Normalisation removes only volatile content: a different tool result or prompt is a new key."""
    other_result = json.loads(json.dumps(LAPTOP).replace("0.3213", "0.0412"))
    other_prompt = json.loads(json.dumps(LAPTOP).replace("Why are declines up?", "Is PRV_C healthy?"))
    assert cassette_key(other_result) != cassette_key(LAPTOP)
    assert cassette_key(other_prompt) != cassette_key(LAPTOP)
    assert cassette_key({**LAPTOP, "model": "claude-sonnet-5-5"}) != cassette_key(LAPTOP)


@pytest.mark.parametrize(("mode", "key", "expected"), [
    ("auto", "", "replay"),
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


def _committed_secret_free_files() -> list[Path]:
    files = [p for p in (ROOT / "evals" / "cassettes").rglob("*.json")]
    files += [p for p in (ROOT / "tests" / "fixtures").rglob("*") if p.is_file()]
    return files


def test_s4_ac1_committed_cassettes_and_fixtures_hold_no_secrets_or_headers() -> None:
    files = _committed_secret_free_files()
    assert files, "the fixture directory should not be empty"
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert redact(text) == text, f"{path} contains a secret-shaped value"
        lowered = text.lower()
        for header in ("x-api-key", "authorization", "anthropic-beta", "x-opencode-session-id"):
            assert header not in lowered, f"{path} contains the {header} header"
        if path.suffix == ".json" and "cassettes" in path.parts:
            record = json.loads(text)
            assert "headers" not in record and "request_headers" not in record, path
