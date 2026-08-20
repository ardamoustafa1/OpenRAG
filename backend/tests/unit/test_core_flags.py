"""Tests for the Redis-backed feature flag service."""

import json
import uuid
from unittest.mock import AsyncMock

import pytest

from app.core.flags import FeatureFlags, flags


@pytest.fixture
def redis():
    client = AsyncMock()
    client.get.return_value = None
    client.set.return_value = True
    return client


@pytest.fixture
def ff(redis):
    service = FeatureFlags()
    service.init_app(redis)
    return service


async def test_returns_default_without_redis():
    service = FeatureFlags()
    assert await service.is_enabled("beta") is False
    assert await service.is_enabled("beta", default=True) is True


async def test_global_flag_enabled(ff, redis):
    redis.get.return_value = json.dumps(True)
    assert await ff.is_enabled("beta") is True


async def test_global_flag_disabled_overrides_default_true(ff, redis):
    redis.get.return_value = json.dumps(False)
    assert await ff.is_enabled("beta", default=True) is False


async def test_missing_flag_falls_back_to_default(ff, redis):
    redis.get.return_value = None
    assert await ff.is_enabled("beta", default=True) is True


async def test_tenant_override_takes_precedence(ff, redis):
    tenant_id = uuid.uuid4()

    async def get(key):
        if key == f"ff:tenant:{tenant_id}:beta":
            return json.dumps(True)
        return json.dumps(False)

    redis.get.side_effect = get
    assert await ff.is_enabled("beta", tenant_id=tenant_id) is True


async def test_falls_back_to_global_when_no_tenant_override(ff, redis):
    tenant_id = uuid.uuid4()

    async def get(key):
        return json.dumps(True) if key.startswith("ff:global:") else None

    redis.get.side_effect = get
    assert await ff.is_enabled("beta", tenant_id=tenant_id) is True


async def test_redis_error_returns_default(ff, redis):
    redis.get.side_effect = ConnectionError("redis down")
    assert await ff.is_enabled("beta", default=True) is True
    assert await ff.is_enabled("beta", default=False) is False


async def test_corrupt_flag_value_returns_default(ff, redis):
    redis.get.return_value = "{not-json"
    assert await ff.is_enabled("beta", default=False) is False


async def test_set_global_flag_writes_json(ff, redis):
    await ff.set_global_flag("beta", True)
    redis.set.assert_awaited_once_with("ff:global:beta", "true")


async def test_set_tenant_flag_writes_scoped_key(ff, redis):
    await ff.set_tenant_flag("beta", "tenant-1", False)
    redis.set.assert_awaited_once_with("ff:tenant:tenant-1:beta", "false")


async def test_setters_are_noops_without_redis():
    service = FeatureFlags()
    await service.set_global_flag("beta", True)  # must not raise
    await service.set_tenant_flag("beta", "t", True)


def test_module_exposes_singleton():
    assert isinstance(flags, FeatureFlags)
