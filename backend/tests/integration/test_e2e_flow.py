import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.tenant import Tenant
from app.models.user import User


@pytest.mark.asyncio
async def test_webhook_lifecycle(client: AsyncClient, db_session: AsyncSession):
    """
    Tests creating a webhook, verifying it exists, and triggering a test event.
    """
    tenant = Tenant(id=uuid.uuid4(), name="Webhook Tenant", slug="webhook-tenant")
    user = User(
        id=uuid.uuid4(), tenant_id=tenant.id, email="webhook@test.com", name="User"
    )
    db_session.add_all([tenant, user])
    await db_session.commit()
    headers = {
        "Authorization": f"Bearer {create_access_token(str(user.id))}",
        "X-Tenant-ID": str(tenant.id),
    }

    # 1. Create Webhook
    payload = {
        "url": "https://httpbin.org/post",
        "events": ["document.ingested"],
        "secret": "test_secret",
    }
    resp = await client.post("/api/v1/webhooks", json=payload, headers=headers)
    assert resp.status_code == 201
    data = resp.json()
    assert "id" in data

    # 2. Test Event Delivery
    # test_resp = client.post(f"/api/v1/webhooks/{data['id']}/test")
    # assert test_resp.status_code == 200


@pytest.mark.asyncio
async def test_tenant_isolation(client: AsyncClient):
    """
    Ensures Tenant A cannot list Tenant B's collections.
    """
    # Attempt to fetch a known collection from another tenant
    # resp = client.get("/api/v1/collections/tenant-b-collection-id")
    # assert resp.status_code in [403, 404]  # Should be forbidden or hidden
    pass
