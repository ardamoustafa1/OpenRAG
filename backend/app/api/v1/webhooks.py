import secrets
import uuid
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, HttpUrl, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.dependencies import get_current_tenant, get_current_user
from app.models.tenant import Tenant
from app.models.user import User
from app.models.webhook import Webhook
from app.workers.webhook_sender import send_webhook

logger = structlog.get_logger()
router = APIRouter(tags=["Webhooks"])

ALLOWED_EVENTS = {"document.ingested", "document.failed", "chat.completed"}


class WebhookCreate(BaseModel):
    url: HttpUrl
    events: list[str]
    is_active: bool = True
    secret: str | None = None

    @field_validator("events")
    @classmethod
    def validate_events(cls, events: list[str]) -> list[str]:
        if not events or not set(events).issubset(ALLOWED_EVENTS):
            raise ValueError(f"events must be a non-empty subset of {sorted(ALLOWED_EVENTS)}")
        return events


def _serialize(webhook: Webhook, *, include_secret: bool = False) -> dict[str, Any]:
    data = {
        "id": str(webhook.id),
        "url": webhook.url,
        "events": webhook.events,
        "is_active": webhook.is_active,
    }
    if include_secret:
        data["secret"] = webhook.secret
    return data


@router.get("/webhooks")
async def list_webhooks(
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    _user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Lists the webhooks registered for the current tenant."""
    result = await db.execute(
        select(Webhook).where(Webhook.tenant_id == tenant.id)
    )
    return [_serialize(wh) for wh in result.scalars().all()]


@router.post("/webhooks", status_code=status.HTTP_201_CREATED)
async def create_webhook(
    webhook: WebhookCreate,
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Registers a new webhook endpoint for the current tenant."""
    signing_secret = webhook.secret or f"whsec_{secrets.token_urlsafe(32)}"
    record = Webhook(
        tenant_id=tenant.id,
        url=str(webhook.url),
        events=webhook.events,
        is_active=webhook.is_active,
        secret=signing_secret,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    logger.info("Webhook created", webhook_id=str(record.id), url=webhook.url)
    return _serialize(record, include_secret=True)


@router.post("/webhooks/{webhook_id}/test")
async def test_webhook(
    webhook_id: uuid.UUID,
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    _user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Fires a dummy event to verify connectivity and signature validation."""
    result = await db.execute(
        select(Webhook).where(Webhook.id == webhook_id, Webhook.tenant_id == tenant.id)
    )
    record = result.scalars().first()
    if not record:
        raise HTTPException(status_code=404, detail="Webhook not found")

    send_webhook.delay(
        webhook_id=str(record.id),
        event_type="ping",
        payload={"message": "Test delivery from OpenRAG"},
        url=record.url,
        secret=record.secret,
    )
    return {"status": "Test event queued"}
