import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import AsyncGenerator

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

# Global ContextVar for tenant_id. Can be set by a middleware and accessed globally
# if we do not want to pass request all the way down, but passing through Dependency is better.
current_tenant_id_var: ContextVar[str | None] = ContextVar(
    "current_tenant_id", default=None
)

# Create the async engine with connection pooling parameters as requested
engine: AsyncEngine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.ENVIRONMENT == "development",
    future=True,
    pool_size=5,  # min_size = 5 (SQLAlchemy handles this via pool_size essentially)
    max_overflow=15,  # max_size = 20 (pool_size + max_overflow)
    pool_timeout=30,  # timeout = 30
    pool_pre_ping=True,
)

# Async session maker factory
async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def set_tenant_context(
    session: AsyncSession,
    tenant_id: str | uuid.UUID,
    user_id: str | uuid.UUID | None = None,
) -> None:
    """Bind this session's transaction to a tenant for Row-Level Security.

    SECURITY: `tenant_id` MUST come from an authenticated principal (the
    `users` row resolved from a verified JWT or API key) — never from a
    client-supplied header. The RLS policies are fail-closed: if this is
    never called, `app.current_tenant_id` is unset and tenant-scoped tables
    return zero rows. That is the intended failure mode; do not "fix" a
    missing-rows bug by setting the GUC from request input.

    `SET LOCAL` scopes the setting to the current transaction, so it is
    discarded on commit/rollback and cannot leak to the next request that
    borrows the same pooled connection.
    """
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )
    if user_id is not None:
        # Used by audit-log triggers.
        await session.execute(
            text("SELECT set_config('app.current_user_id', :user_id, true)"),
            {"user_id": str(user_id)},
        )


@asynccontextmanager
async def tenant_session(
    tenant_id: str | uuid.UUID, user_id: str | uuid.UUID | None = None
) -> AsyncGenerator[AsyncSession, None]:
    """Open a session already bound to `tenant_id` for RLS.

    For code that runs outside the HTTP request cycle (Celery tasks,
    background jobs, scheduled work) where there is no `get_current_user` to
    establish the tenant context. Because the RLS policies are fail-closed,
    a background session opened WITHOUT this helper sees zero rows in every
    tenant-scoped table.

    `tenant_id` must be a tenant the job was legitimately dispatched for —
    it is trusted exactly as much as whatever enqueued the job.
    """
    async with async_session_factory() as session:
        await set_tenant_context(session, tenant_id, user_id)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency yielding a database session.

    The session starts with NO tenant context. `get_current_user` calls
    `set_tenant_context()` on this same (dependency-cached) session once it
    has authenticated the caller, using the tenant from the user's own row.
    Unauthenticated routes therefore run with RLS fully closed rather than
    with a tenant the client asked for.
    """
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
