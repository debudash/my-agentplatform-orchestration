"""ISS-100: an `Authorization: Bearer <token>` value reached logs with only the word "Bearer" masked.

Found by: S12's planted-secret log test (S12-AC2), which plants an Authorization header with a scheme.
"""

import pytest

from yuno.observability.logging import redact, redact_obj


@pytest.mark.parametrize("text", [
    "authorization: Bearer planted-bearer-value",
    'headers={"Authorization": "Bearer planted-bearer-value"}',
    "Authorization=Basic planted-bearer-value",
])
def test_iss100_authorization_scheme_and_credential_are_both_masked(text: str) -> None:
    assert "planted-bearer-value" not in redact(text)
    assert "planted-bearer-value" not in str(redact_obj({"h": text}))


def test_iss100_a_bare_header_value_is_still_masked() -> None:
    assert "planted-raw" not in redact("x-api-key: planted-raw")
