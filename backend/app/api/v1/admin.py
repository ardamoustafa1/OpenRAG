from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.dependencies import (
    get_current_tenant,
    get_redis,
    require_api_key_permission,
)
from app.models.chat import Conversation
from app.models.document import Document
from app.models.tenant import Tenant
from app.models.types import RedisClient
from app.models.user import User
from app.services.quota_manager import quota_manager

router = APIRouter(tags=["Tenant Admin"])


def verify_tenant_admin(
    user: User = Depends(require_api_key_permission("admin")),
) -> User:
    if user.role not in ["super_admin", "tenant_admin"]:
        raise HTTPException(status_code=403, detail="Tenant Admin privileges required")
    return user


@router.get("/admin/dashboard")
async def get_dashboard_summary(
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    admin: User = Depends(verify_tenant_admin),
    redis: RedisClient = Depends(get_redis),
) -> dict[str, Any]:
    """Returns aggregated metrics for the Tenant Admin Dashboard."""

    # User Count
    user_count = await db.scalar(
        select(func.count(User.id)).where(User.tenant_id == tenant.id)
    )

    # Document Count
    doc_count = await db.scalar(
        select(func.count(Document.id)).where(Document.tenant_id == tenant.id)
    )

    # Conversation Count
    chat_count = await db.scalar(
        select(func.count(Conversation.id)).where(Conversation.tenant_id == tenant.id)
    )

    # Usage (from Redis)
    tokens_used = await redis.get(f"tenant:{tenant.id}:usage:tokens")

    return {
        "users": user_count or 0,
        "documents": doc_count or 0,
        "conversations": chat_count or 0,
        "tokens_used_this_month": int(tokens_used) if tokens_used else 0,
    }


@router.get("/admin/settings")
async def get_settings(
    tenant: Tenant = Depends(get_current_tenant),
    admin: User = Depends(verify_tenant_admin),
) -> dict[str, Any]:
    return {"settings": tenant.settings}


@router.patch("/admin/settings")
async def update_settings(
    settings_update: dict[str, Any],
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    admin: User = Depends(verify_tenant_admin),
) -> dict[str, Any]:
    # Merge existing settings with updates
    current = tenant.settings or {}
    current.update(settings_update)

    tenant.settings = current
    await db.commit()

    return {"message": "Settings updated", "settings": tenant.settings}


@router.post("/admin/settings/webhook")
async def register_webhook(
    url: str,
    secret: str,
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    admin: User = Depends(verify_tenant_admin),
) -> dict[str, str]:
    """Saves webhook config to tenant settings."""
    settings = tenant.settings or {}
    settings["webhook"] = {"url": url, "secret": secret}
    tenant.settings = settings
    await db.commit()

    # Fire a test webhook event async
    import asyncio

    from app.services.notification import notification_service

    asyncio.create_task(
        notification_service.send_webhook(
            url, "ping", {"message": "Webhook configured successfully"}, secret
        )
    )

    return {"message": "Webhook registered and ping event dispatched"}


@router.get("/admin/usage")
async def get_detailed_usage(
    tenant: Tenant = Depends(get_current_tenant),
    admin: User = Depends(verify_tenant_admin),
) -> dict[str, Any]:
    """Returns quota limits vs current usage."""
    token_status = await quota_manager.check_quota(str(tenant.id), "tokens")
    doc_status = await quota_manager.check_quota(str(tenant.id), "documents")
    user_status = await quota_manager.check_quota(str(tenant.id), "users")

    return {
        "tokens": {
            "used": token_status.used,
            "limit": token_status.limit,
            "percentage": token_status.percentage,
        },
        "documents": {
            "used": doc_status.used,
            "limit": doc_status.limit,
            "percentage": doc_status.percentage,
        },
        "users": {
            "used": user_status.used,
            "limit": user_status.limit,
            "percentage": user_status.percentage,
        },
    }
