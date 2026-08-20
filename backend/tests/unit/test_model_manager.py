"""Tests for tenant model allowlisting and quota checks."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.llm.model_manager import ModelManager


@pytest.fixture
def manager():
    return ModelManager()


def _tenant(settings):
    return SimpleNamespace(id=uuid.uuid4(), settings=settings)


# ─── is_model_allowed ──────────────────────────────────────────────────────────


def test_unconfigured_allowlist_permits_any_model(manager):
    """No `allowed_models` key at all = no restriction configured."""
    tenant = _tenant({"default_model": "llama3.3-70b"})
    assert manager.is_model_allowed(tenant, "anything") is True


def test_explicitly_empty_allowlist_denies_everything(manager):
    """An admin-configured empty allowlist means 'no model is permitted'."""
    tenant = _tenant({"allowed_models": []})
    assert manager.is_model_allowed(tenant, "llama3.3-70b") is False


def test_allowlist_permits_listed_model(manager):
    tenant = _tenant({"allowed_models": ["llama3.3-70b", "phi-4-mini"]})
    assert manager.is_model_allowed(tenant, "phi-4-mini") is True


def test_allowlist_denies_unlisted_model(manager):
    tenant = _tenant({"allowed_models": ["llama3.3-70b"]})
    assert manager.is_model_allowed(tenant, "gpt-4o") is False


def test_allowlist_matching_is_case_sensitive(manager):
    tenant = _tenant({"allowed_models": ["llama3.3-70b"]})
    assert manager.is_model_allowed(tenant, "Llama3.3-70B") is False


@pytest.mark.parametrize("bad", ["llama3.3-70b", 42, {"a": 1}, None])
def test_malformed_allowlist_fails_closed(manager, bad):
    tenant = _tenant({"allowed_models": bad})
    assert manager.is_model_allowed(tenant, "llama3.3-70b") is False


def test_none_settings_is_treated_as_unconfigured(manager):
    tenant = _tenant(None)
    assert manager.is_model_allowed(tenant, "anything") is True


def test_allowlist_accepts_set_and_tuple(manager):
    assert manager.is_model_allowed(_tenant({"allowed_models": ("a",)}), "a") is True
    assert manager.is_model_allowed(_tenant({"allowed_models": {"a"}}), "a") is True


# ─── check_quota ───────────────────────────────────────────────────────────────


def _quota_manager(used, limit):
    qm = MagicMock()
    qm.check_quota = AsyncMock(return_value=SimpleNamespace(used=used, limit=limit))
    return qm


async def test_check_quota_allows_within_limit(manager):
    with patch("app.services.quota_manager.quota_manager", _quota_manager(100, 1000)):
        assert await manager.check_quota(_tenant({}), 50) is True


async def test_check_quota_rejects_over_limit(manager):
    with patch("app.services.quota_manager.quota_manager", _quota_manager(990, 1000)):
        assert await manager.check_quota(_tenant({}), 50) is False


async def test_check_quota_allows_exactly_at_limit(manager):
    with patch("app.services.quota_manager.quota_manager", _quota_manager(950, 1000)):
        assert await manager.check_quota(_tenant({}), 50) is True


async def test_check_quota_unlimited_plan(manager):
    with patch("app.services.quota_manager.quota_manager", _quota_manager(10**9, -1)):
        assert await manager.check_quota(_tenant({}), 10**6) is True


# ─── preload_ollama_model ──────────────────────────────────────────────────────


async def test_preload_posts_to_ollama(manager):
    instance = MagicMock()
    instance.post = AsyncMock()
    instance.__aenter__ = AsyncMock(return_value=instance)
    instance.__aexit__ = AsyncMock(return_value=False)

    with patch("app.llm.model_manager.httpx.AsyncClient", return_value=instance):
        await manager.preload_ollama_model("llama3.3-70b")

    assert instance.post.await_args.kwargs["json"]["model"] == "llama3.3-70b"


async def test_preload_swallows_connection_errors(manager):
    instance = MagicMock()
    instance.post = AsyncMock(side_effect=ConnectionError("no ollama"))
    instance.__aenter__ = AsyncMock(return_value=instance)
    instance.__aexit__ = AsyncMock(return_value=False)

    with patch("app.llm.model_manager.httpx.AsyncClient", return_value=instance):
        await manager.preload_ollama_model("llama3.3-70b")  # must not raise
