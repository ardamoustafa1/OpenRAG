from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.webhook_dispatcher import webhook_dispatcher

pytestmark = pytest.mark.asyncio


def _webhook(wh_id, tenant_id, events, url="https://example.com/hook", secret="s3cr3t", is_active=True):
    return SimpleNamespace(
        id=wh_id, tenant_id=tenant_id, events=events, url=url, secret=secret, is_active=is_active
    )


def _db_session_returning(webhooks):
    session = AsyncMock()
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = webhooks
    mock_result = MagicMock()
    mock_result.scalars.return_value = mock_scalars
    session.execute.return_value = mock_result
    return session


def _fake_tenant_session(webhooks):
    @asynccontextmanager
    async def _cm(tenant_id, user_id=None):
        yield _db_session_returning(webhooks)

    return _cm


async def test_dispatch_enqueues_matching_active_webhooks():
    matching = _webhook("wh1", "t1", ["document.ingested"])
    fake_send = MagicMock()

    with (
        patch(
            "app.core.db.tenant_session",
            new=_fake_tenant_session([matching]),
        ),
        patch("app.workers.webhook_sender.send_webhook", fake_send),
    ):
        count = await webhook_dispatcher.dispatch_event(
            "t1", "document.ingested", {"document_id": "d1"}
        )

    assert count == 1
    fake_send.delay.assert_called_once_with(
        webhook_id="wh1",
        event_type="document.ingested",
        payload={"document_id": "d1"},
        url="https://example.com/hook",
        secret="s3cr3t",
    )


async def test_dispatch_skips_webhooks_for_a_different_event():
    other_event = _webhook("wh1", "t1", ["chat.completed"])
    fake_send = MagicMock()

    with (
        patch("app.core.db.tenant_session", new=_fake_tenant_session([other_event])),
        patch("app.workers.webhook_sender.send_webhook", fake_send),
    ):
        count = await webhook_dispatcher.dispatch_event("t1", "document.ingested", {})

    assert count == 0
    fake_send.delay.assert_not_called()


async def test_dispatch_returns_zero_when_no_webhooks_registered():
    with (
        patch("app.core.db.tenant_session", new=_fake_tenant_session([])),
        patch("app.workers.webhook_sender.send_webhook", MagicMock()),
    ):
        count = await webhook_dispatcher.dispatch_event("t1", "document.ingested", {})

    assert count == 0
