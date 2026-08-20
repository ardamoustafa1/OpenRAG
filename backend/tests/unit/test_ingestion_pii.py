from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.workers.ingestion_tasks import _redact_pii_in_chunks

pytestmark = pytest.mark.asyncio


def _tenant(mode: str | None):
    settings = {"pii_redaction_mode": mode} if mode is not None else {}
    return SimpleNamespace(settings=settings)


async def test_redacts_pii_and_flags_chunk():
    db = AsyncMock()
    db.get.return_value = _tenant("mask")
    chunks = [{"text": "Contact us at admin@corp.com for details."}]

    result = await _redact_pii_in_chunks(db, chunks, "tenant-1", "doc-1")

    assert "admin@corp.com" not in result[0]["text"]
    assert result[0]["pii_redacted"] is True
    db.add.assert_called_once()
    db.commit.assert_awaited()


async def test_mode_off_skips_redaction():
    db = AsyncMock()
    db.get.return_value = _tenant("off")
    chunks = [{"text": "Contact us at admin@corp.com for details."}]

    result = await _redact_pii_in_chunks(db, chunks, "tenant-1", "doc-1")

    assert result[0]["text"] == "Contact us at admin@corp.com for details."
    assert "pii_redacted" not in result[0]
    db.add.assert_not_called()


async def test_no_pii_present_does_not_write_audit_log():
    db = AsyncMock()
    db.get.return_value = _tenant("mask")
    chunks = [{"text": "The quarterly report shows strong growth."}]

    result = await _redact_pii_in_chunks(db, chunks, "tenant-1", "doc-1")

    assert result[0]["text"] == "The quarterly report shows strong growth."
    db.add.assert_not_called()


async def test_missing_tenant_falls_back_to_global_default():
    db = AsyncMock()
    db.get.return_value = None  # tenant not found
    chunks = [{"text": "Email: a@b.com"}]

    result = await _redact_pii_in_chunks(db, chunks, "tenant-1", "doc-1")

    # Global default (settings.PII_DEFAULT_MODE) is "mask"
    assert "a@b.com" not in result[0]["text"]


async def test_global_kill_switch_disables_redaction(monkeypatch):
    monkeypatch.setattr(
        "app.workers.ingestion_tasks.settings.PII_REDACTION_ENABLED", False
    )
    db = AsyncMock()
    chunks = [{"text": "Email: a@b.com"}]

    result = await _redact_pii_in_chunks(db, chunks, "tenant-1", "doc-1")

    assert result[0]["text"] == "Email: a@b.com"
    db.get.assert_not_called()
