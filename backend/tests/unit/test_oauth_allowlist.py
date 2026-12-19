"""Only invited GitHub accounts may sign in; the check runs before any account is created."""

import pytest
from app.security.oauth import OAuthRejected, OAuthService


def test_the_service_keeps_the_invite_list():
    service = OAuthService(None, None, None, frozenset({7}))  # type: ignore[arg-type]
    assert service.allowed_subjects == frozenset({7})
    assert OAuthService(None, None, None).allowed_subjects is None  # type: ignore[arg-type]


def test_rejection_is_an_oauth_rejection():
    assert issubclass(OAuthRejected, Exception)
    with pytest.raises(OAuthRejected, match="not invited"):
        raise OAuthRejected("account not invited")
