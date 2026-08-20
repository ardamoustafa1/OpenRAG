import base64
import hashlib
from typing import TYPE_CHECKING, Any

import structlog
from cryptography.fernet import Fernet, MultiFernet
from redis.asyncio import Redis as _Redis
from sqlalchemy import String, TypeDecorator

from app.core.config import settings

logger = structlog.get_logger()

if TYPE_CHECKING:
    RedisClient = _Redis[Any]
else:
    RedisClient = _Redis


def _derive_fernet_key(secret: str) -> bytes:
    """Derive a 32-byte url-safe-base64 Fernet key from an arbitrary-length secret."""
    return base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())


# MultiFernet always ENCRYPTS with the first key, but DECRYPTS by trying each
# key in order. Keying it off ENCRYPTION_KEY + ENCRYPTION_KEY_PREVIOUS means
# rotating the encryption key doesn't strand previously-encrypted database
# columns — they stay readable until an operator re-encrypts them under the
# new key and drops ENCRYPTION_KEY_PREVIOUS.
#
# NOTE: this is deliberately NOT derived from SECRET_KEY. SECRET_KEY signs
# JWTs; conflating the two means a JWT key rotation silently re-keys every
# encrypted column, and a leak of either secret compromises both.
def _build_fernet() -> MultiFernet:
    keys = [Fernet(_derive_fernet_key(settings.ENCRYPTION_KEY))]
    if settings.ENCRYPTION_KEY_PREVIOUS:
        keys.append(Fernet(_derive_fernet_key(settings.ENCRYPTION_KEY_PREVIOUS)))
    return MultiFernet(keys)


_fernet = _build_fernet()


def reload_fernet() -> None:
    """Rebuild the Fernet chain from the current settings.

    Used by tests and by secret-rotation flows that mutate
    ENCRYPTION_KEY/ENCRYPTION_KEY_PREVIOUS after import time.
    """
    global _fernet
    _fernet = _build_fernet()


class EncryptedString(TypeDecorator[Any]):
    """
    SQLAlchemy TypeDecorator that seamlessly encrypts data on write and
    decrypts it on read using Fernet symmetric encryption.
    """

    impl = String
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        try:
            return _fernet.encrypt(value.encode("utf-8")).decode("utf-8")
        except Exception as e:
            logger.error("Failed to encrypt value", error=str(e))
            raise ValueError("Encryption failed") from e

    def process_result_value(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        try:
            return _fernet.decrypt(value.encode("utf-8")).decode("utf-8")
        except Exception as e:
            logger.error("Failed to decrypt value", error=str(e))
            # Return raw value as fallback if it was already plaintext before encryption was enabled,
            # though in strict environments you should raise an error.
            return value
