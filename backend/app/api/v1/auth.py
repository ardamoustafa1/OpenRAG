import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from jwt.exceptions import PyJWTError as JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.dependencies import get_current_user, get_redis
from app.core.rate_limit import limiter
from app.core.security import (
    add_token_to_blacklist,
    create_access_token,
    create_refresh_token,
    decode_token_with_rotation,
    get_password_hash,
    is_token_blacklisted,
    verify_password,
)
from app.models.tenant import Tenant
from app.models.types import RedisClient
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    MFADisableRequest,
    MFALoginRequest,
    MFASetupResponse,
    MFAVerifyRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshTokenRequest,
    Token,
    UserProfileUpdate,
)
from app.schemas.users import UserResponse
from app.services.email import email_service
from app.services.oidc import oidc_service

logger = structlog.get_logger()

router = APIRouter(prefix="/auth", tags=["Authentication"])

# `type` claim for single-purpose password-reset tokens. Anything other than
# "access" is rejected by get_current_user, so these cannot be replayed
# against the API.
PASSWORD_RESET_TOKEN_TYPE = "password_reset"

# Number of single-use MFA recovery codes minted at setup time.
MFA_RECOVERY_CODE_COUNT = 10


def generate_recovery_codes(count: int = MFA_RECOVERY_CODE_COUNT) -> list[str]:
    """Generate `count` single-use MFA recovery codes, formatted `xxxxxxxx-xxxxxxxx`.

    64 bits of entropy each: enough that even a leaked hash list is not
    worth brute-forcing, while staying short enough to write down.
    """
    return [
        f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(count)
    ]


def hash_recovery_code(code: str) -> str:
    """Hash a recovery code for storage.

    Plain SHA-256 (not a password KDF) is appropriate here because the codes
    are 64 bits of `secrets`-generated randomness rather than user-chosen
    strings — there is no low-entropy guess space for an offline attacker to
    enumerate. The same construction is already used for API keys.
    """
    normalized = code.strip().replace(" ", "").lower()
    return hashlib.sha256(normalized.encode()).hexdigest()


def consume_recovery_code(user: User, code: str) -> bool:
    """Validate `code` against the user's unused recovery codes.

    Marks the matching code used (single-use) and returns True. Returns False
    if there is no unused match. Comparison is constant-time per entry.
    """
    stored = user.mfa_recovery_codes or []
    candidate = hash_recovery_code(code)
    matched = False
    updated: list[dict[str, Any]] = []
    for entry in stored:
        if (
            not matched
            and not entry.get("used_at")
            and secrets.compare_digest(str(entry.get("hash", "")), candidate)
        ):
            matched = True
            entry = {**entry, "used_at": datetime.now(UTC).isoformat()}
        updated.append(entry)

    if matched:
        # Reassign (rather than mutate in place) so SQLAlchemy detects the
        # change on this JSONB column.
        user.mfa_recovery_codes = updated
    return matched

DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$CoGwdo5Ram0NQQihFIKQ0g"
    "$nC6GgeLuigabtnnizpJH2faH73L9Sba3MWRfCPFvyj8"
)


@router.post("/login", response_model=Token)
@limiter.limit("5/minute")
async def login(
    request: Request,
    credentials: LoginRequest,
    db: AsyncSession = Depends(get_db_session),
    redis: RedisClient = Depends(get_redis),
) -> Any:
    """Login with email and password."""
    cache_key = f"login_failures:{credentials.email}"
    failures = await redis.get(cache_key)
    if failures and int(failures) >= 5:
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts. Account locked for 15 minutes.",
        )
    # Note: Rate limiting should be applied here via slowapi decorator in main router inclusion
    stmt = select(User).where(User.email == credentials.email)
    user = (await db.execute(stmt)).scalars().first()

    if not user or not user.hashed_password:
        # Prevent timing attacks by hashing anyway
        verify_password(credentials.password, DUMMY_PASSWORD_HASH)
        await redis.incr(cache_key)
        await redis.expire(cache_key, 900)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not verify_password(credentials.password, user.hashed_password):
        await redis.incr(cache_key)
        await redis.expire(cache_key, 900)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    await redis.delete(cache_key)

    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    # MFA Check
    if user.mfa_enabled:
        raise HTTPException(
            status_code=403, detail="MFA required. Use /auth/login/mfa with your code."
        )

    # Generate tokens
    access_token = create_access_token(subject=user.id)
    refresh_token = create_refresh_token(subject=user.id)

    # We could log this in audit log here or rely on Middleware

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


@router.post("/logout")
async def logout(
    request: Request,
    refresh_req: RefreshTokenRequest,
    current_user: User = Depends(get_current_user),
    redis: RedisClient = Depends(get_redis),
) -> Any:
    """Logout by blacklisting the current access and refresh tokens."""
    # Blacklist logic
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        access_token = auth_header.split(" ")[1]
        await add_token_to_blacklist(redis, access_token, expires_in=3600)
    await add_token_to_blacklist(redis, refresh_req.refresh_token, expires_in=86400 * 7)

    return {"message": "Successfully logged out"}


@router.post("/login/mfa", response_model=Token)
@limiter.limit("5/minute")
async def login_with_mfa(
    request: Request,
    credentials: MFALoginRequest,
    db: AsyncSession = Depends(get_db_session),
    redis: RedisClient = Depends(get_redis),
) -> Any:
    """Login for users with MFA enabled. Requires email, password, and TOTP code."""
    cache_key = f"login_failures:{credentials.email}"
    failures = await redis.get(cache_key)
    if failures and int(failures) >= 5:
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts. Account locked for 15 minutes.",
        )
    stmt = select(User).where(User.email == credentials.email)
    user = (await db.execute(stmt)).scalars().first()

    if not user or not user.hashed_password:
        verify_password(credentials.password, DUMMY_PASSWORD_HASH)
        await redis.incr(cache_key)
        await redis.expire(cache_key, 900)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not verify_password(credentials.password, user.hashed_password):
        await redis.incr(cache_key)
        await redis.expire(cache_key, 900)
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    if not user.mfa_enabled or not user.mfa_secret:
        raise HTTPException(
            status_code=400, detail="MFA is not enabled for this account"
        )

    # Verify TOTP code, falling back to a single-use recovery code for users
    # who have lost their authenticator device.
    totp = pyotp.TOTP(user.mfa_secret)
    if not totp.verify(credentials.mfa_code, valid_window=1):
        if consume_recovery_code(user, credentials.mfa_code):
            # The code is burned whether or not the rest of the login
            # succeeds — a recovery code is strictly single-use.
            await db.commit()
        else:
            await redis.incr(cache_key)
            await redis.expire(cache_key, 900)
            raise HTTPException(status_code=401, detail="Invalid MFA code")

    await redis.delete(cache_key)

    access_token = create_access_token(subject=user.id)
    refresh_token = create_refresh_token(subject=user.id)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


@router.post("/mfa/setup", response_model=MFASetupResponse)
async def setup_mfa(
    current_user: User = Depends(get_current_user),
    redis: RedisClient = Depends(get_redis),
) -> Any:
    """Generate TOTP secret and QR code URI."""
    if current_user.mfa_enabled:
        raise HTTPException(status_code=400, detail="MFA already enabled")

    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(
        name=current_user.email, issuer_name="Enterprise RAG"
    )

    # Recovery codes are shown ONCE, here. Only their hashes are persisted
    # (on /mfa/verify), so they cannot be re-displayed later.
    recovery_codes = generate_recovery_codes()

    # Temporarily stash the pending secret + recovery-code hashes in Redis for
    # 10 minutes. Nothing is written to the user row until the TOTP code is
    # verified, so an abandoned setup leaves no state behind.
    await redis.setex(
        f"mfa_setup:{current_user.id}",
        600,
        json.dumps(
            {
                "secret": secret,
                "recovery_hashes": [hash_recovery_code(c) for c in recovery_codes],
            }
        ),
    )

    return {
        "secret": secret,
        "provisioning_uri": provisioning_uri,
        "recovery_codes": recovery_codes,
    }


@router.post("/mfa/verify")
async def verify_mfa(
    req: MFAVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    redis: RedisClient = Depends(get_redis),
) -> Any:
    """Verify TOTP code and enable MFA."""
    if current_user.mfa_enabled:
        raise HTTPException(status_code=400, detail="MFA already enabled")

    pending = await redis.get(f"mfa_setup:{current_user.id}")
    if not pending:
        raise HTTPException(
            status_code=400, detail="MFA setup session expired or not started"
        )

    if isinstance(pending, bytes):
        pending = pending.decode("utf-8")

    try:
        payload = json.loads(pending)
        pending_secret = payload["secret"]
        recovery_hashes = payload.get("recovery_hashes", [])
    except (ValueError, TypeError, KeyError):
        # Backwards compatibility: sessions started before recovery codes
        # existed stored the bare secret string.
        pending_secret = pending
        recovery_hashes = []

    totp = pyotp.TOTP(pending_secret)
    if not totp.verify(req.code):
        raise HTTPException(status_code=400, detail="Invalid MFA code")

    current_user.mfa_secret = pending_secret
    current_user.mfa_enabled = True
    current_user.mfa_recovery_codes = [
        {"hash": h, "used_at": None} for h in recovery_hashes
    ]
    await db.commit()
    await redis.delete(f"mfa_setup:{current_user.id}")

    return {"message": "MFA enabled successfully"}


@router.post("/mfa/disable")
async def disable_mfa(
    req: MFADisableRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> Any:
    """Disable MFA for the current user.

    Requires re-proving BOTH factors — the current password and a valid TOTP
    (or single-use recovery) code — so that a stolen session token alone
    cannot strip the account's second factor.
    """
    if not current_user.mfa_enabled or not current_user.mfa_secret:
        raise HTTPException(
            status_code=400, detail="MFA is not enabled for this account"
        )

    if not current_user.hashed_password or not verify_password(
        req.password, current_user.hashed_password
    ):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    totp = pyotp.TOTP(current_user.mfa_secret)
    if not totp.verify(req.code, valid_window=1) and not consume_recovery_code(
        current_user, req.code
    ):
        raise HTTPException(status_code=401, detail="Invalid MFA code")

    current_user.mfa_enabled = False
    current_user.mfa_secret = None
    # Drop the recovery codes too: leaving them behind would let an old code
    # re-authenticate against a future MFA enrolment.
    current_user.mfa_recovery_codes = None
    await db.commit()

    return {"message": "MFA disabled successfully"}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> Any:
    """Get current user profile."""
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_me(
    profile: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> Any:
    """Update current user profile."""
    if profile.name:
        current_user.name = profile.name
    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.post("/password-reset")
async def request_password_reset(
    req: PasswordResetRequest, db: AsyncSession = Depends(get_db_session)
) -> Any:
    """Request a password reset link."""
    stmt = select(User).where(User.email == req.email)
    user = (await db.execute(stmt)).scalars().first()

    if user:
        # NOTE: token_type is deliberately NOT "access". A reset token is
        # emailed in cleartext to an address that may not even belong to the
        # account owner yet; minting it as a full access token would turn a
        # single "forgot password" request into a complete API credential.
        reset_token = create_access_token(
            subject=user.id,
            expires_delta=timedelta(minutes=15),
            token_type=PASSWORD_RESET_TOKEN_TYPE,
        )
        # Send real password reset email (logs to console in dev mode)
        await email_service.send_password_reset(
            to_email=user.email,
            reset_token=reset_token,
            username=getattr(user, "name", None) or user.email.split("@")[0],
        )

    # Always return 200 to prevent user enumeration
    return {"message": "If that email exists, a reset link has been sent."}


@router.post("/password-reset/confirm")
async def confirm_password_reset(
    req: PasswordResetConfirm,
    db: AsyncSession = Depends(get_db_session),
    redis: RedisClient = Depends(get_redis),
) -> Any:
    """Confirm password reset using the token."""
    if await is_token_blacklisted(redis, req.token):
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")

    try:
        payload = decode_token_with_rotation(req.token)
        user_id = payload.get("sub")
    except JWTError:
        raise HTTPException(
            status_code=400, detail="Invalid or expired reset token."
        ) from None

    # Only a token minted by /password-reset may reset a password — an access
    # or refresh token must not be accepted here.
    if payload.get("type") != PASSWORD_RESET_TOKEN_TYPE:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")

    stmt = select(User).where(User.id == user_id)
    user = (await db.execute(stmt)).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    user.hashed_password = get_password_hash(req.new_password)
    await db.commit()

    await add_token_to_blacklist(redis, req.token, expires_in=900)

    return {"message": "Password successfully reset."}


def _resolve_oidc_config(tenant: Tenant, provider: str) -> dict[str, Any]:
    """Pull one provider's OIDC config out of `Tenant.settings`.

    Supported shapes in `tenant.settings["oidc_config"]`:
      1. keyed by provider:  {"okta": {"client_id": ..., ...}}
      2. a single provider:  {"provider": "okta", "client_id": ..., ...}
    """
    oidc_config = (tenant.settings or {}).get("oidc_config") or {}
    if not isinstance(oidc_config, dict) or not oidc_config:
        raise HTTPException(
            status_code=404, detail="OIDC is not configured for this tenant"
        )

    config = oidc_config.get(provider)
    if config is None and oidc_config.get("provider") == provider:
        config = oidc_config

    if not isinstance(config, dict) or not config:
        raise HTTPException(
            status_code=404,
            detail=f"OIDC provider '{provider}' is not configured for this tenant",
        )

    missing = [
        key
        for key in ("client_id", "client_secret", "server_metadata_url")
        if not config.get(key)
    ]
    if missing:
        raise HTTPException(
            status_code=500,
            detail=f"OIDC config for '{provider}' is missing: {', '.join(missing)}",
        )
    return config


async def _get_tenant_by_slug(db: AsyncSession, slug: str) -> Tenant:
    tenant = (
        (await db.execute(select(Tenant).where(Tenant.slug == slug))).scalars().first()
    )
    if not tenant or not tenant.is_active:
        raise HTTPException(status_code=404, detail="Tenant not found or inactive")
    return tenant


@router.get("/oidc/{provider}/login")
async def oidc_login(
    request: Request,
    provider: str,
    tenant: str,
    db: AsyncSession = Depends(get_db_session),
) -> Any:
    """Start an OIDC authorization-code flow.

    `tenant` is the tenant slug; its `settings["oidc_config"]` supplies the
    client credentials and discovery URL. Redirects the browser to the IdP.
    """
    tenant_obj = await _get_tenant_by_slug(db, tenant)
    config = _resolve_oidc_config(tenant_obj, provider)

    client = oidc_service.get_client(f"{tenant_obj.slug}__{provider}", config)
    redirect_uri = config.get("redirect_uri") or str(
        request.url_for("oidc_callback", provider=provider)
    )

    # Remember which tenant this flow belongs to. Kept in the signed session
    # cookie next to Authlib's own state/nonce so the callback cannot be
    # pointed at a different tenant than the one that started the flow.
    request.session["oidc_tenant_slug"] = tenant_obj.slug

    return await oidc_service.generate_login_url(client, request, redirect_uri)


@router.get("/oidc/{provider}/callback", name="oidc_callback", response_model=Token)
async def oidc_callback(
    request: Request,
    provider: str,
    db: AsyncSession = Depends(get_db_session),
) -> Any:
    """Complete the OIDC flow and issue this API's own JWTs.

    Looks the user up by (sso_provider, sso_subject) within the tenant, falling
    back to a verified email match, and provisions a new user when the tenant
    has `auto_provision` enabled.
    """
    tenant_slug = request.session.get("oidc_tenant_slug")
    if not tenant_slug:
        raise HTTPException(
            status_code=400, detail="No OIDC login in progress for this session"
        )

    tenant_obj = await _get_tenant_by_slug(db, tenant_slug)
    config = _resolve_oidc_config(tenant_obj, provider)
    client = oidc_service.get_client(f"{tenant_obj.slug}__{provider}", config)

    try:
        userinfo = await oidc_service.verify_callback(client, request)
    except Exception as e:
        logger.warning(
            "OIDC callback verification failed",
            provider=provider,
            tenant=tenant_slug,
            error=str(e),
        )
        raise HTTPException(status_code=401, detail="OIDC authentication failed") from e
    finally:
        request.session.pop("oidc_tenant_slug", None)

    if not userinfo:
        raise HTTPException(status_code=401, detail="OIDC authentication failed")

    subject = userinfo.get("sub")
    email = userinfo.get("email")
    if not subject or not email:
        # Without a stable subject we cannot bind the identity to a row, and
        # without an email we cannot fall back to matching an existing user.
        raise HTTPException(
            status_code=401, detail="OIDC userinfo is missing 'sub' or 'email'"
        )

    # 1. Existing SSO binding
    user = (
        (
            await db.execute(
                select(User).where(
                    User.tenant_id == tenant_obj.id,
                    User.sso_provider == provider,
                    User.sso_subject == str(subject),
                )
            )
        )
        .scalars()
        .first()
    )

    # 2. Otherwise link to a matching local account, but only once the IdP has
    #    asserted the address is verified — otherwise a self-registered
    #    account at the IdP could claim any existing user's email.
    if user is None:
        if userinfo.get("email_verified") is False:
            raise HTTPException(
                status_code=403, detail="OIDC email address is not verified"
            )
        user = (
            (
                await db.execute(
                    select(User).where(
                        User.tenant_id == tenant_obj.id, User.email == email
                    )
                )
            )
            .scalars()
            .first()
        )
        if user is not None:
            user.sso_provider = provider
            user.sso_subject = str(subject)

    # 3. Otherwise provision, if the tenant allows it
    if user is None:
        if not config.get("auto_provision", True):
            raise HTTPException(
                status_code=403,
                detail="No account for this identity and auto-provisioning is disabled",
            )
        user = User(
            tenant_id=tenant_obj.id,
            email=email,
            name=userinfo.get("name") or str(email).split("@")[0],
            # Role never comes from IdP-supplied claims by default: a
            # self-asserted "groups" claim must not be able to mint an admin.
            role=config.get("default_role", "viewer"),
            hashed_password=None,
            sso_provider=provider,
            sso_subject=str(subject),
            is_active=True,
        )
        db.add(user)

    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    user.last_login_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(user)

    return {
        "access_token": create_access_token(subject=user.id),
        "refresh_token": create_refresh_token(subject=user.id),
        "token_type": "bearer",
    }


@router.post("/refresh", response_model=Token)
async def refresh_access_token(
    req: RefreshTokenRequest,
    redis: RedisClient = Depends(get_redis),
    db: AsyncSession = Depends(get_db_session),
) -> Any:
    """Issue a new access token using a valid refresh token."""
    if await is_token_blacklisted(redis, req.refresh_token):
        raise HTTPException(status_code=401, detail="Refresh token revoked")

    try:
        payload = decode_token_with_rotation(req.refresh_token)
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user_id = payload.get("sub")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid refresh token") from None

    stmt = select(User).where(User.id == user_id)
    user = (await db.execute(stmt)).scalars().first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User inactive or deleted")

    new_access = create_access_token(subject=user.id)
    new_refresh = create_refresh_token(subject=user.id)

    # Blacklist old refresh token to enable token rotation
    await add_token_to_blacklist(redis, req.refresh_token, expires_in=86400 * 7)

    return {
        "access_token": new_access,
        "refresh_token": new_refresh,
        "token_type": "bearer",
    }
