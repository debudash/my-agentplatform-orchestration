"""ISS-134: the card-number pattern redacted part of a UUID whose leading groups are all digits.

Found by: test_s4_ac1_committed_cassettes_hold_no_secrets_or_headers after the 2026-10-19 live baseline: a
Handoff quoting Proposed Action IDs was flagged "secret-shaped value" in a Cassette and in baseline.json.
"""

import pytest
from services import jsonlog

from yuno.observability.logging import redact

UUIDS = ["56374379-4389-4823-9a1c-0b2d4e6f8a10", "12345678-1234-1234-1234-123456789012",
         "c9417bc2-02a9-4a9e-97f3-783325111111"]


@pytest.mark.parametrize("uuid", UUIDS)
@pytest.mark.parametrize("redactor", [redact, jsonlog.redact])
def test_iss134_uuids_are_not_card_numbers(uuid: str, redactor) -> None:
    text = f"Action IDs: c9417bc2-02a9-4a9e-97f3-78332511cbaf (M-06), {uuid} (M-08)."
    assert redactor(text) == text


@pytest.mark.parametrize("redactor", [redact, jsonlog.redact])
def test_iss134_card_numbers_are_still_redacted(redactor) -> None:
    for card in ["4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111", "5500005555555559"]:
        assert card not in redactor(f"card {card}, then more"), card
        assert card not in redactor(f"card:{card}"), card
