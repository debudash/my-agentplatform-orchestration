"""S12-AC2: the stand-in services (which never import yuno) redact exactly like the platform's logger.

The stand-ins hold no configured secrets, so nothing is registered there: parity is over the pattern list.
"""

import pytest
from services import jsonlog

from yuno.observability.logging import _SECRET_PATTERNS
from yuno.observability.logging import redact as platform_redact

CASES = [
    "key sk-ant-api03-PLANTEDsecretKEY0123456789 in a message",
    "GET https://api.telegram.org/bot123456789:AAH-planted-bot-token-abcdefghijklmnop/sendMessage",
    "token 123456789:AAHplantedbottokenabcdefghijklmnopqrst alone",
    "card 4111 1111 1111 1111 and 4111-1111-1111-1111",
    "authorization: Bearer planted-bearer-value",
    'headers={"Authorization": "Bearer planted-bearer-value"}',
    "Authorization=Basic planted-bearer-value",
    "x-api-key: planted-raw next-word-kept",
    "X-Telegram-Bot-Api-Secret-Token: planted-webhook-secret",
    "nothing secret here, merchant M-08 moved 5% from PRV_B",
]


@pytest.mark.parametrize("text", CASES)
def test_s12_ac2_stand_in_redaction_matches_the_platform(text: str) -> None:
    assert jsonlog.redact(text) == platform_redact(text)


def test_s12_ac2_stand_in_pattern_list_is_the_platform_list() -> None:
    assert [(p.pattern, p.flags, r) for p, r in jsonlog._SECRET_PATTERNS] == \
        [(p.pattern, p.flags, r) for p, r in _SECRET_PATTERNS]
