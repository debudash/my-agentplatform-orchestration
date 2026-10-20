"""ISS-138: after ISS-134, card numbers joined by a dash to hex letters ("card-4111...") were no longer redacted.

Found by: /code-review of the ISS-133..137 fixes, which ran redact() on "card-4111111111111111".
"""

import pytest
from services import jsonlog

from yuno.observability.logging import redact

CARDS = ["card-4111111111111111", "id-4111 1111 1111 1111", "4111111111111111-ab", "acid-4111-1111-1111-1111",
         "ref-5500005555555559.", "bead-4111111111111111 x"]


@pytest.mark.parametrize("text", CARDS)
@pytest.mark.parametrize("redactor", [redact, jsonlog.redact])
def test_iss138_card_numbers_next_to_hex_and_dash_are_redacted(text: str, redactor) -> None:
    assert "***pan***" in redactor(text)


@pytest.mark.parametrize("uuid", ["56374379-4389-4823-9a1c-0b2d4e6f8a10", "12345678-1234-1234-1234-123456789012",
                                  "ABCDEF12-1234-5678-9012-123456789012"])
@pytest.mark.parametrize("redactor", [redact, jsonlog.redact])
def test_iss138_full_uuids_still_pass(uuid: str, redactor) -> None:
    for text in [f"action {uuid} approved", f"Action IDs: M-05 {uuid}; M-13 {uuid}"]:
        assert redactor(text) == text
