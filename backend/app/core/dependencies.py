from typing import AsyncGenerator

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from jwt.exceptions import PyJWTError as JWTError
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db_session, set_tenant_context
from app.core.security import (
    decode_token_with_rotation,
    is_token_blacklisted,
    verify_api_key,
)
from app.models.tenant import Tenant
from app.models.types import RedisClient
from app.models.user import ApiKey, User

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login", auto_error=False
)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


# Redis dependency placeholder
async def get_redis() -> AsyncGenerator[RedisClient, None]:
    """Dependency to get Redis client."""
    client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        yield client
    finally:
        await client.close()


async def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    api_key_val: str | None = Depends(api_key_header),
    db: AsyncSession = Depends(get_db_session),
    redis: RedisClient = Depends(get_redis),
) -> User:
    """
    Validate the token or API key and return the current active User.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    user: User | None = None
    # None means "not an API-key request" (JWT session — unrestricted by
    # scope, gated by role instead). A list means "API-key request", scoped
    # by `require_api_key_permission` below: empty = no scopes configured
    # (unrestricted, same as an API key predating this field), non-empty =
    # only those named permissions are allowed.
    request.state.api_key_permissions = None

    # 1. API Key Auth
    if api_key_val:
        # Expected format: "prefix.raw_key"
        parts = api_key_val.split(".", 1)
        if len(parts) == 2:
            prefix, raw_key = parts
            stmt = select(ApiKey).where(
                ApiKey.key_prefix == prefix, ApiKey.is_active.is_(True)
            )
            result = await db.execute(stmt)
            api_key_obj = result.scalars().first()
            if api_key_obj and verify_api_key(api_key_val, api_key_obj.key_hash):
                # Retrieve user associated with the API key
                user_stmt = select(User).where(
                    User.id == api_key_obj.user_id, User.is_active.is_(True)
                )
                user = (await db.execute(user_stmt)).scalars().first()
                if user is not None:
                    request.state.api_key_permissions = api_key_obj.permissions or []

    # 2. JWT Auth
    elif token:
        if await is_token_blacklisted(redis, token):
            raise HTTPException(status_code=401, detail="Token has been revoked")

        try:
            payload = decode_token_with_rotation(token)
            user_id: str | None = payload.get("sub")
            if user_id is None:
                raise credentials_exception
            token_type = payload.get("type")
            if token_type != "access":
                raise HTTPException(status_code=401, detail="Invalid token type")
        except JWTError:
            raise credentials_exception from None

        user_stmt = select(User).where(User.id == user_id)
        user = (await db.execute(user_stmt)).scalars().first()

    if not user:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    requested_tenant_id = request.headers.get("X-Tenant-ID")
    if requested_tenant_id and requested_tenant_id != str(user.tenant_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not belong to requested tenant",
        )

    # Attach to request state for middlewares to access. This is the ONLY
    # place request.state.tenant_id is populated, and it comes from the
    # authenticated user's row — never from the X-Tenant-ID header, which is
    # only ever used above as an assertion to reject.
    request.state.user_id = user.id
    request.state.tenant_id = user.tenant_id

    # Bind the RLS tenant GUC on the same session the route will use. FastAPI
    # caches dependencies per request, so `db` here is the very session
    # injected into the endpoint.
    await set_tenant_context(db, user.tenant_id, user.id)

    return user


async def get_current_tenant(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> Tenant:
    """Get the active tenant associated with the current user."""
    stmt = select(Tenant).where(Tenant.id == current_user.tenant_id)
    tenant = (await db.execute(stmt)).scalars().first()
    if not tenant or not tenant.is_active:
        raise HTTPException(status_code=403, detail="Tenant is inactive or not found")
    return tenant


class RoleChecker:
    """Dependency class to check user roles."""

    def __init__(self, allowed_roles: list[str]):
        self.allowed_roles = allowed_roles

    def __call__(self, user: User = Depends(get_current_user)) -> User:
        if user.role not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operation not permitted for your role",
            )
        return user


def require_role(roles: list[str]) -> RoleChecker:
    """Returns a dependency that checks if the user has one of the required roles."""
    return RoleChecker(roles)


class ApiKeyPermissionChecker:
    """
    Enforces `ApiKey.permissions` scoping on routes reachable via API key.

    JWT-authenticated requests (`request.state.api_key_permissions is None`)
    are unaffected — scoping only applies to API-key traffic. An API key with
    an empty `permissions` list is unrestricted (matches the previous,
    unscoped behavior for keys created before this field was enforced);
    a non-empty list must contain the route's required permission.
    """

    def __init__(self, permission: str):
        self.permission = permission

    def __call__(
        self, request: Request, user: User = Depends(get_current_user)
    ) -> User:
        scopes = getattr(request.state, "api_key_permissions", None)
        if scopes and self.permission not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"API key is missing required permission: {self.permission}",
            )
        return user


def require_api_key_permission(permission: str) -> ApiKeyPermissionChecker:
    """Returns a dependency that enforces one `ApiKey.permissions` scope."""
    return ApiKeyPermissionChecker(permission)
