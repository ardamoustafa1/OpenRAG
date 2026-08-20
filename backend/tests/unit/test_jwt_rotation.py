import jwt
import pytest

from app.core.config import settings
from app.core.security import decode_token_with_rotation


def _make_token(secret: str) -> str:
    return jwt.encode({"sub": "user-1"}, secret, algorithm=settings.ALGORITHM)


def test_decodes_token_signed_with_current_key(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "current-key")
    monkeypatch.setattr(settings, "SECRET_KEY_PREVIOUS", None)

    token = _make_token("current-key")
    payload = decode_token_with_rotation(token)
    assert payload["sub"] == "user-1"


def test_decodes_token_signed_with_previous_key_after_rotation(monkeypatch):
    """
    Simulates a rotation: a token issued before rotation (signed with the old
    key) must still verify after SECRET_KEY is rotated, as long as the old
    key is kept as SECRET_KEY_PREVIOUS.
    """
    old_token = _make_token("old-key")

    monkeypatch.setattr(settings, "SECRET_KEY", "new-key")
    monkeypatch.setattr(settings, "SECRET_KEY_PREVIOUS", "old-key")

    payload = decode_token_with_rotation(old_token)
    assert payload["sub"] == "user-1"


def test_new_tokens_are_always_signed_with_current_key(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "new-key")
    monkeypatch.setattr(settings, "SECRET_KEY_PREVIOUS", "old-key")

    new_token = _make_token("new-key")
    payload = decode_token_with_rotation(new_token)
    assert payload["sub"] == "user-1"


def test_rejects_token_not_signed_with_either_key(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "new-key")
    monkeypatch.setattr(settings, "SECRET_KEY_PREVIOUS", "old-key")

    forged_token = _make_token("some-other-key")
    with pytest.raises(jwt.exceptions.PyJWTError):
        decode_token_with_rotation(forged_token)


def test_rejects_stale_token_when_no_previous_key_configured(monkeypatch):
    old_token = _make_token("old-key")

    monkeypatch.setattr(settings, "SECRET_KEY", "new-key")
    monkeypatch.setattr(settings, "SECRET_KEY_PREVIOUS", None)

    with pytest.raises(jwt.exceptions.PyJWTError):
        decode_token_with_rotation(old_token)
