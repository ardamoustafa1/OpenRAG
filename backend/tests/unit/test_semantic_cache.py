import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.rag.semantic_cache import SemanticCache


@pytest.fixture
def redis_mock():
    redis = AsyncMock()
    redis.get.return_value = None
    redis.hgetall.return_value = {}
    redis.hlen.return_value = 0

    pipe = MagicMock()
    pipe.set = MagicMock(return_value=pipe)
    pipe.hset = MagicMock(return_value=pipe)
    pipe.expire = MagicMock(return_value=pipe)
    pipe.execute = AsyncMock(return_value=[True, True, True, True])
    redis.pipeline = MagicMock(return_value=pipe)
    return redis


@pytest.fixture
def cache(redis_mock, monkeypatch):
    monkeypatch.setattr(
        "app.rag.semantic_cache.settings.RAG_SEMANTIC_CACHE_ENABLED", True
    )
    return SemanticCache(redis_client=redis_mock)


async def test_get_miss_returns_none(cache):
    assert await cache.get("col", "any query", [1.0, 0.0]) is None


async def test_exact_hit_returns_results(cache, redis_mock):
    results = [{"id": "1", "rrf_score": 0.5, "payload": {"text": "hello"}}]

    async def fake_get(key):
        if key.startswith("semcache:exact:"):
            return json.dumps(results).encode()
        return None

    redis_mock.get.side_effect = fake_get
    assert await cache.get("col", "Any Query") == results


async def test_exact_hit_is_case_insensitive(cache, redis_mock):
    """Normalized query text must produce the same exact-match key."""
    key_a = cache._exact_key("col", "0", "What is   RAG?")
    key_b = cache._exact_key("col", "0", "what is rag?")
    assert key_a == key_b


async def test_semantic_hit_above_threshold(cache, redis_mock):
    results = [{"id": "1", "rrf_score": 0.5, "payload": {"text": "hi"}}]
    stored_vec = [1.0, 0.0, 0.0]
    redis_mock.hgetall.return_value = {b"entry1": json.dumps(stored_vec).encode()}

    async def fake_get(key):
        if key.startswith("semcache:res:"):
            return json.dumps(results).encode()
        return None

    redis_mock.get.side_effect = fake_get

    # Identical direction vector → cosine 1.0 ≥ threshold
    assert await cache.get("col", "different words", [2.0, 0.0, 0.0]) == results


async def test_semantic_miss_below_threshold(cache, redis_mock):
    redis_mock.hgetall.return_value = {b"entry1": json.dumps([1.0, 0.0, 0.0]).encode()}
    # Orthogonal vector → cosine 0 < threshold
    assert await cache.get("col", "different words", [0.0, 1.0, 0.0]) is None


async def test_invalidate_bumps_version(cache, redis_mock):
    await cache.invalidate("col")
    redis_mock.incr.assert_awaited_once_with("semcache:ver:col")


async def test_set_writes_exact_and_semantic_keys(cache, redis_mock):
    await cache.set("col", "q", [1.0, 0.0], [{"id": "1", "payload": {}}])
    pipe = redis_mock.pipeline.return_value
    assert pipe.set.call_count == 2  # exact key + result key
    assert pipe.hset.call_count == 1  # semantic index entry
    pipe.execute.assert_awaited_once()


async def test_disabled_cache_is_noop(redis_mock, monkeypatch):
    monkeypatch.setattr(
        "app.rag.semantic_cache.settings.RAG_SEMANTIC_CACHE_ENABLED", False
    )
    cache = SemanticCache(redis_client=redis_mock)
    assert await cache.get("col", "q", [1.0]) is None
    await cache.set("col", "q", [1.0], [])
    redis_mock.get.assert_not_awaited()
    redis_mock.pipeline.assert_not_called()
