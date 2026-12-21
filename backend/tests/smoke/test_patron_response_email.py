# SPDX-License-Identifier: AGPL-3.0-or-later
"""A walk-in or anonymized borrower must not break the staff card lookup."""

import pytest
from pydantic import ValidationError

from app.schemas.user import UserResponse, validate_email_allow_test

pytestmark = pytest.mark.smoke


def patron(email):
    return UserResponse(
        id=42, email=email, first_name="Alex", last_name="River", role="patron",
        is_active=True, library_card="CARD42", phone=None, address=None,
        email_verified=False, track_reading_history=False,
    )


@pytest.mark.parametrize("email", ["walkin+abcdef123456@no-email.local", "anonymized-patron@system.local"])
def test_internal_addresses_are_hidden_only_on_output(email):
    assert patron(email).model_dump()["email"] is None
    with pytest.raises(ValueError):
        validate_email_allow_test(email)


def test_normal_redacted_and_malformed_addresses():
    assert patron("reader@example.org").email == "reader@example.org"
    assert patron(None).email is None
    with pytest.raises(ValidationError):
        patron("reader@elsewhere.local")
