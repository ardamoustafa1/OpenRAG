"""Route-level tests for the (now DB-backed) webhooks API — regression guard
for the migration off the old in-memory MOCK_WEBHOOKS store, which lost every
registration on restart and refused to work at all in production.
"""

import uuid
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.dependencies import get_current_tenant, get_current_user, get_db_session
from app.main import app

pytestmark = pytest.mark.asyncio


def _override_deps(user, tenant, db_session):
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db_session] = lambda: db_session
    app.dependency_overrides[get_current_tenant] = lambda: tenant


async def test_create_webhook_persists_and_returns_secret(
    mock_db_session, mock_current_user, mock_current_tenant
):
    _override_deps(mock_current_user, mock_current_tenant, mock_db_session)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/webhooks",
                json={
                    "url": "https://example.com/hook",
                    "events": ["document.ingested"],
                },
            )
        assert response.status_code == 201
        body = response.json()
        assert body["url"] == "https://example.com/hook"
        assert body["events"] == ["document.ingested"]
        assert body["secret"].startswith("whsec_")
        # A real row was actually added to the session, not an in-memory dict.
        mock_db_session.add.assert_called_once()
        mock_db_session.commit.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


async def test_create_webhook_rejects_unknown_event_type(
    mock_db_session, mock_current_user, mock_current_tenant
):
    _override_deps(mock_current_user, mock_current_tenant, mock_db_session)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/webhooks",
                json={"url": "https://example.com/hook", "events": ["not.a.real.event"]},
            )
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


async def test_list_webhooks_returns_tenant_rows_without_secret(
    mock_db_session, mock_current_user, mock_current_tenant
):
    from app.models.webhook import Webhook

    row = Webhook(
        id=uuid.uuid4(),
        tenant_id=mock_current_tenant.id,
        url="https://example.com/hook",
        events=["chat.completed"],
        is_active=True,
        secret="whsec_should_not_be_returned",
    )
    mock_db_session.execute.return_value.scalars.return_value.all.return_value = [row]
    _override_deps(mock_current_user, mock_current_tenant, mock_db_session)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/webhooks")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["url"] == "https://example.com/hook"
        assert "secret" not in body[0]
    finally:
        app.dependency_overrides.clear()


async def test_test_webhook_404_when_not_found(
    mock_db_session, mock_current_user, mock_current_tenant
):
    mock_db_session.execute.return_value.scalars.return_value.first.return_value = None
    _override_deps(mock_current_user, mock_current_tenant, mock_db_session)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                f"/api/v1/webhooks/{uuid.uuid4()}/test"
            )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


async def test_test_webhook_queues_delivery_when_found(
    mock_db_session, mock_current_user, mock_current_tenant
):
    from app.models.webhook import Webhook

    row = Webhook(
        id=uuid.uuid4(),
        tenant_id=mock_current_tenant.id,
        url="https://example.com/hook",
        events=["document.ingested"],
        is_active=True,
        secret="whsec_abc",
    )
    mock_db_session.execute.return_value.scalars.return_value.first.return_value = row
    _override_deps(mock_current_user, mock_current_tenant, mock_db_session)

    with patch("app.api.v1.webhooks.send_webhook") as fake_send:
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.post(f"/api/v1/webhooks/{row.id}/test")
        finally:
            app.dependency_overrides.clear()

    assert response.status_code == 200
    fake_send.delay.assert_called_once_with(
        webhook_id=str(row.id),
        event_type="ping",
        payload={"message": "Test delivery from OpenRAG"},
        url="https://example.com/hook",
        secret="whsec_abc",
    )
