import importlib

from app.core.config import settings


def _reload_types_module():
    """
    app.models.types derives its Fernet key(s) from settings at import time,
    so tests that change ENCRYPTION_KEY/ENCRYPTION_KEY_PREVIOUS must reload it to
    pick up the new keys.
    """
    import app.models.types as types_module

    return importlib.reload(types_module)


def test_encrypt_decrypt_round_trip_with_current_key(monkeypatch):
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "current-encryption-key")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY_PREVIOUS", None)
    types_module = _reload_types_module()

    encrypted = types_module._fernet.encrypt(b"sensitive-value").decode()
    decrypted = types_module._fernet.decrypt(encrypted.encode()).decode()
    assert decrypted == "sensitive-value"


def test_decrypts_value_encrypted_under_previous_key_after_rotation(monkeypatch):
    """
    Simulates rotation: a column value encrypted before ENCRYPTION_KEY changed
    must still decrypt afterwards, as long as the old key is retained as
    ENCRYPTION_KEY_PREVIOUS (MultiFernet tries each key in order).
    """
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "old-encryption-key")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY_PREVIOUS", None)
    types_module = _reload_types_module()
    encrypted_before_rotation = types_module._fernet.encrypt(b"stored-value").decode()

    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "new-encryption-key")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY_PREVIOUS", "old-encryption-key")
    types_module = _reload_types_module()

    decrypted = types_module._fernet.decrypt(
        encrypted_before_rotation.encode()
    ).decode()
    assert decrypted == "stored-value"


def test_new_values_are_encrypted_under_the_current_key(monkeypatch):
    """New writes must use the CURRENT key, not the previous one — MultiFernet
    always encrypts with the first key in its list."""
    monkeypatch.setattr(settings, "ENCRYPTION_KEY", "new-encryption-key")
    monkeypatch.setattr(settings, "ENCRYPTION_KEY_PREVIOUS", "old-encryption-key")
    types_module = _reload_types_module()

    encrypted = types_module._fernet.encrypt(b"fresh-value").decode()

    # Decrypting with ONLY the new key (no fallback) must succeed
    from cryptography.fernet import Fernet

    current_only = Fernet(types_module._derive_fernet_key("new-encryption-key"))
    assert current_only.decrypt(encrypted.encode()).decode() == "fresh-value"
