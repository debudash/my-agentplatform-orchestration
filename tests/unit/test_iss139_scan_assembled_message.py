"""ISS-139: the Cassette secret scan read streamed chunks, so a UUID split across two chunks looked like a card number.

Found by: test_s4_ac1_committed_cassettes_hold_no_secrets_or_headers after the Sonnet recording: one chunk held
"02 91474817-9387", the rest of the UUID came in the next chunk.
"""

import json
from pathlib import Path

from tests.unit.test_s4_gateway_modes import scan

UUID = "91474817-9387-4a1c-9e2d-0b2d4e6f8a10"


def _sse(pieces: list[str]) -> str:
    return "".join(f'event: content_block_delta\ndata: {{"delta": {{"type": "text_delta", "text": {json.dumps(p)}}}}}\n\n'
                   for p in pieces)


def _cassette(tmp_path: Path, pieces: list[str]) -> Path:
    path = tmp_path / "cassettes" / "ab" / "ab01.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(pieces)
    path.write_text(json.dumps({"key": "ab01", "streamed": True, "response": _sse(pieces),
                                "message": {"content": [{"type": "text", "text": text}]}}), encoding="utf-8")
    return path


def test_iss139_a_uuid_split_across_chunks_is_not_a_card_number(tmp_path: Path) -> None:
    assert scan([_cassette(tmp_path, [f"Merchants M-02 {UUID[:13]}", UUID[13:] + " approved"])]) == []


def test_iss139_a_key_split_across_chunks_is_caught(tmp_path: Path) -> None:
    key = "sk-ant-api03-PLANTEDfakeKEY0000000000"
    assert any("secret-shaped" in p for p in scan([_cassette(tmp_path, ["leaked " + key[:9], key[9:] + " here"])]))
