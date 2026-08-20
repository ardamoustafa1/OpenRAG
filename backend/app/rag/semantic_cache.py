"""Redis-backed semantic cache for retrieval results.

Two-level lookup:
  1. Exact match on the normalized query text (O(1)).
  2. Semantic match: cosine similarity between the query embedding and the
     embeddings of recently cached queries (capped scan).

Invalidation is version-based: every ingestion or deletion in a collection
bumps `semcache:ver:{collection}`. All cache keys embed the version, so stale
entries become unreachable immediately and expire via TTL — no SCAN needed.
"""

import hashlib
import json
import unicodedata
import uuid
from typing import Any

import numpy as np
import structlog
from redis.asyncio import Redis

from app.core.config import settings
from app.models.types import RedisClient

logger = structlog.get_logger()

MAX_SEMANTIC_ENTRIES = 64


class SemanticCache:
    def __init__(self, redis_client: RedisClient | None = None):
        self.redis = redis_client or Redis.from_url(settings.REDIS_URL)
        self.threshold = settings.RAG_SEMANTIC_CACHE_THRESHOLD
        self.ttl = settings.RAG_SEMANTIC_CACHE_TTL_SECONDS

    # ─── Key helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def _normalize_query(query: str) -> str:
        return " ".join(unicodedata.normalize("NFKC", query).casefold().split())

    async def _version(self, collection_name: str) -> str:
        ver = await self.redis.get(f"semcache:ver:{collection_name}")
        return ver.decode() if isinstance(ver, bytes) else (ver or "0")

    def _exact_key(self, collection_name: str, version: str, query: str) -> str:
        digest = hashlib.sha256(self._normalize_query(query).encode()).hexdigest()[:32]
        return f"semcache:exact:{collection_name}:v{version}:{digest}"

    def _index_key(self, collection_name: str, version: str) -> str:
        return f"semcache:idx:{collection_name}:v{version}"

    def _result_key(self, collection_name: str, version: str, entry_id: str) -> str:
        return f"semcache:res:{collection_name}:v{version}:{entry_id}"

    # ─── Public API ────────────────────────────────────────────────────────────

    async def get(
        self,
        collection_name: str,
        query: str,
        query_vector: list[float] | None = None,
    ) -> list[dict[str, Any]] | None:
        """Return cached retrieval results, or None on miss."""
        if not settings.RAG_SEMANTIC_CACHE_ENABLED:
            return None
        try:
            version = await self._version(collection_name)

            # Level 1: exact normalized-query match
            cached = await self.redis.get(
                self._exact_key(collection_name, version, query)
            )
            if cached:
                logger.info("Semantic cache hit (exact)", collection=collection_name)
                return json.loads(cached)  # type: ignore[no-any-return]

            # Level 2: semantic similarity scan
            if query_vector is None:
                return None
            index = await self.redis.hgetall(self._index_key(collection_name, version))
            if not index:
                return None

            q_vec = np.array(query_vector, dtype=np.float32)
            q_norm = np.linalg.norm(q_vec)
            if q_norm == 0:
                return None
            q_vec = q_vec / q_norm

            best_id, best_sim = None, 0.0
            for entry_id, emb_json in index.items():
                emb = np.array(json.loads(emb_json), dtype=np.float32)
                norm = np.linalg.norm(emb)
                if norm == 0:
                    continue
                sim = float(np.dot(q_vec, emb / norm))
                if sim > best_sim:
                    best_id, best_sim = entry_id, sim

            if best_id is not None and best_sim >= self.threshold:
                entry_id = best_id.decode() if isinstance(best_id, bytes) else best_id
                cached = await self.redis.get(
                    self._result_key(collection_name, version, entry_id)
                )
                if cached:
                    logger.info(
                        "Semantic cache hit (similarity)",
                        collection=collection_name,
                        similarity=round(best_sim, 4),
                    )
                    return json.loads(cached)  # type: ignore[no-any-return]
                # Result expired but index entry lingers — clean it up
                await self.redis.hdel(
                    self._index_key(collection_name, version), entry_id
                )

            return None
        except Exception as e:
            logger.warning("Semantic cache lookup failed", error=str(e))
            return None

    async def set(
        self,
        collection_name: str,
        query: str,
        query_vector: list[float],
        results: list[dict[str, Any]],
    ) -> None:
        """Cache retrieval results under both exact and semantic keys."""
        if not settings.RAG_SEMANTIC_CACHE_ENABLED:
            return
        try:
            version = await self._version(collection_name)
            payload = json.dumps(results)
            entry_id = uuid.uuid4().hex
            index_key = self._index_key(collection_name, version)

            # Round embeddings to shrink the index hash (~2x smaller payloads)
            compact_vec = [round(float(v), 5) for v in query_vector]

            pipe = self.redis.pipeline()
            pipe.set(
                self._exact_key(collection_name, version, query), payload, ex=self.ttl
            )
            pipe.set(
                self._result_key(collection_name, version, entry_id),
                payload,
                ex=self.ttl,
            )
            pipe.hset(index_key, entry_id, json.dumps(compact_vec))
            pipe.expire(index_key, self.ttl)
            await pipe.execute()

            # Cap the semantic index size (evict arbitrary oldest-ish entries)
            size = await self.redis.hlen(index_key)
            if size > MAX_SEMANTIC_ENTRIES:
                fields = await self.redis.hkeys(index_key)
                to_evict = fields[: size - MAX_SEMANTIC_ENTRIES]
                if to_evict:
                    await self.redis.hdel(index_key, *to_evict)
        except Exception as e:
            logger.warning("Semantic cache store failed", error=str(e))

    async def invalidate(self, collection_name: str) -> None:
        """Bump the collection version — all existing entries become unreachable."""
        try:
            await self.redis.incr(f"semcache:ver:{collection_name}")
            logger.info("Semantic cache invalidated", collection=collection_name)
        except Exception as e:
            logger.warning("Semantic cache invalidation failed", error=str(e))


semantic_cache = SemanticCache()
