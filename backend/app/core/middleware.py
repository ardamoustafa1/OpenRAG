import uuid
from typing import Any, Callable

import structlog
from fastapi import Request, Response
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.db import async_session_factory
from app.models.log import AuditLog

logger = structlog.get_logger()


async def log_audit_event_async(
    action: str,
    resource_type: str,
    user_id: uuid.UUID | None,
    tenant_id: uuid.UUID | None,
    ip_address: str | None,
    user_agent: str | None,
) -> None:
    async with async_session_factory() as db:
        try:
            log_entry = AuditLog(
                action=action,
                resource_type=resource_type,
                # Derive resource ID deterministically from the resource_type (path)
                resource_id=uuid.uuid5(
                    uuid.NAMESPACE_URL, "http://internal" + resource_type
                ),
                user_id=user_id,
                tenant_id=tenant_id,
                ip_address=ip_address,
                user_agent=user_agent,
            )
            db.add(log_entry)
            await db.commit()
        except Exception as e:
            logger.error("Failed to write audit log", error=str(e))


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Middleware to add standard security headers to every response.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Any]
    ) -> Response:
        response = await call_next(request)
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        # Relaxed CSP for Next.js hydration and SSE streams
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self' http://localhost:* ws://localhost:*; script-src 'self'; style-src 'self' 'unsafe-inline'"
        )
        return response  # type: ignore[no-any-return]


class TenantMiddleware(BaseHTTPMiddleware):
    """
    Records the tenant the CLIENT claims to be acting as, from the X-Tenant-ID
    header (or, later, the host/subdomain).

    SECURITY: this value is attacker-controlled and is therefore stored as
    `request.state.requested_tenant_id` — a *request*, not a fact. It must
    never be used to scope a query or to set the `app.current_tenant_id`
    Postgres GUC that RLS depends on. `get_current_user` is the only place
    allowed to populate `request.state.tenant_id`, and it does so from the
    authenticated user's own row after checking it against this header.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Any]
    ) -> Response:
        request.state.requested_tenant_id = request.headers.get("X-Tenant-ID")
        # Deliberately left unset until authentication resolves it.
        request.state.tenant_id = None

        response = await call_next(request)
        return response  # type: ignore[no-any-return]


class AuditMiddleware(BaseHTTPMiddleware):
    """
    Middleware to log high-level API access events to the audit_logs table async.
    In a real-world scenario, this might be handled via a background task or message queue
    to avoid delaying the HTTP response, but for demonstration, we'll log it directly if applicable.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Any]
    ) -> Response:
        response = await call_next(request)

        if request.method in ["POST", "PUT", "PATCH", "DELETE"]:
            # We extract user_id and tenant_id from request.state
            user_id = getattr(request.state, "user_id", None)
            tenant_id = getattr(request.state, "tenant_id", None)

            ip_address = request.client.host if request.client else None
            user_agent = request.headers.get("user-agent")

            # Run the audit logging after the response is returned, keeping context alive safely
            response.background = BackgroundTask(
                log_audit_event_async,
                action=request.method,
                resource_type=request.url.path[:100],
                user_id=user_id,
                tenant_id=tenant_id,
                ip_address=ip_address,
                user_agent=user_agent,
            )
        return response  # type: ignore[no-any-return]
