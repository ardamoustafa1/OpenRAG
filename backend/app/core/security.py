import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from passlib.context import CryptContext

from app.core.config import settings
from app.models.types import RedisClient

# Setup Argon2 hasher
pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify plain password against hashed version."""
    return pwd_context.verify(plain_password, hashed_password)  # type: ignore[no-any-return]


def get_password_hash(password: str) -> str:
    """Generate Argon2 hash for password."""
    return pwd_context.hash(password)  # type: ignore[no-any-return]


def _is_asymmetric(algorithm: str) -> bool:
    """RS*/ES*/PS* use a keypair; HS* uses the shared SECRET_KEY."""
    return algorithm.startswith(("RS", "ES", "PS"))


def get_signing_key() -> str:
    """Key used to SIGN tokens: the RSA private key for asymmetric algorithms,
    otherwise the shared symmetric secret."""
    if _is_asymmetric(settings.ALGORITHM):
        if not settings.JWT_PRIVATE_KEY:
            raise RuntimeError(
                f"ALGORITHM={settings.ALGORITHM} requires JWT_PRIVATE_KEY to be set"
            )
        return settings.JWT_PRIVATE_KEY
    return settings.SECRET_KEY


def get_verification_keys() -> list[str]:
    """Keys to try when VERIFYING a token, current first then previous.

    For asymmetric algorithms verification uses the PUBLIC key(s); for HS256
    the same shared secret both signs and verifies.
    """
    if _is_asymmetric(settings.ALGORITHM):
        if not settings.JWT_PUBLIC_KEY:
            raise RuntimeError(
                f"ALGORITHM={settings.ALGORITHM} requires JWT_PUBLIC_KEY to be set"
            )
        keys = [settings.JWT_PUBLIC_KEY]
        if settings.JWT_PUBLIC_KEY_PREVIOUS:
            keys.append(settings.JWT_PUBLIC_KEY_PREVIOUS)
        return keys
    keys = [settings.SECRET_KEY]
    if settings.SECRET_KEY_PREVIOUS:
        keys.append(settings.SECRET_KEY_PREVIOUS)
    return keys


def create_access_token(
    subject: str | Any,
    expires_delta: timedelta | None = None,
    token_type: str = "access",
) -> str:
    """Create a short-lived JWT.

    `token_type` lands in the `type` claim. It defaults to "access" — the only
    value `get_current_user` will accept. Single-purpose tokens (password
    reset, email verification, ...) MUST pass their own type so that a token
    minted for one narrow purpose can never be replayed as a full API
    credential.
    """
    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
    else:
        expire = datetime.now(UTC) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )

    if isinstance(subject, dict):
        to_encode = subject.copy()
        if "sub" in to_encode:
            to_encode["sub"] = str(to_encode["sub"])
    else:
        to_encode = {"sub": str(subject)}

    to_encode.update({"exp": expire, "type": token_type})

    return jwt.encode(to_encode, get_signing_key(), algorithm=settings.ALGORITHM)


def create_refresh_token(subject: str | Any) -> str:
    """Create a long-lived JWT refresh token."""
    expire = datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    if isinstance(subject, dict):
        to_encode = subject.copy()
        if "sub" in to_encode:
            to_encode["sub"] = str(to_encode["sub"])
    else:
        to_encode = {"sub": str(subject)}

    to_encode.update({"exp": expire, "type": "refresh"})

    return jwt.encode(to_encode, get_signing_key(), algorithm=settings.ALGORITHM)


def generate_api_key() -> tuple[str, str, str]:
    """
    Generates a secure API key.
    Returns: (raw_key, prefix, hashed_key)
    Format: erag_{prefix}_{secret}
    """
    prefix = secrets.token_hex(4)  # 8 characters
    secret = secrets.token_urlsafe(32)
    raw_key = f"erag_{prefix}_{secret}"
    hashed_key = hashlib.sha256(raw_key.encode()).hexdigest()
    return raw_key, f"erag_{prefix}", hashed_key


def verify_api_key(plain_key: str, hashed_key: str) -> bool:
    """Verify an API key against its SHA-256 hashed version."""
    return hashlib.sha256(plain_key.encode()).hexdigest() == hashed_key


def decode_token_with_rotation(token: str) -> dict[str, Any]:
    """
    Decode and verify a JWT, trying the current verification key first and the
    previous one second. This is what makes key rotation zero-downtime: tokens
    are always SIGNED with the current key, but sessions issued before a
    rotation still VERIFY successfully (against the previous key) until they
    naturally expire — no forced mass logout on rotation.

    For HS256 the pair is SECRET_KEY / SECRET_KEY_PREVIOUS; for RS256 (and
    other asymmetric algorithms) it is JWT_PUBLIC_KEY / JWT_PUBLIC_KEY_PREVIOUS.

    Raises jwt.exceptions.PyJWTError if the token is invalid against every
    configured key.
    """
    keys = get_verification_keys()
    last_error: jwt.exceptions.PyJWTError | None = None
    for key in keys:
        try:
            return jwt.decode(token, key, algorithms=[settings.ALGORITHM])
        except jwt.exceptions.PyJWTError as e:
            last_error = e
    assert last_error is not None
    raise last_error


async def add_token_to_blacklist(
    redis: RedisClient, token: str, expires_in: int
) -> None:
    """
    Add a token to the Redis blacklist with a TTL.
    Stores the SHA256 hash of the token to save memory and avoid storing full JWTs.
    """
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    await redis.setex(f"blacklist:{token_hash}", expires_in, "true")


async def is_token_blacklisted(redis: RedisClient, token: str) -> bool:
    """
    Check if a token's hash is in the Redis blacklist.
    """
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return await redis.exists(f"blacklist:{token_hash}") > 0
