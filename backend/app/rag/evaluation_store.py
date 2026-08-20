"""Persistence for RAG evaluation runs.

The ``/evaluation/metrics`` dashboard must report what this tenant's retrieval
pipeline actually measured, so every ``/evaluation/run`` is appended to a
per-tenant Redis list and the dashboard aggregates over that history.

Redis (rather than a new Postgres table) keeps this additive: evaluation runs
are append-only telemetry with a bounded retention window, not relational
business data, and no schema migration is needed to start recording them.

When a tenant has never run an evaluation the store returns ``None`` and the
API reports "no data" — it never substitutes a plausible-looking constant.
"""

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import structlog

from app.core.config import settings
from app.models.types import RedisClient

logger = structlog.get_logger()

# Keep a bounded window of runs per tenant; enough for a trend, cheap to store.
MAX_RUNS_PER_TENANT = 100
RUN_TTL_SECONDS = 60 * 60 * 24 * 180  # 180 days


@dataclass
class EvaluationRun:
    """One recorded ``POST /evaluation/run`` result."""

    hit_rate: float
    mrr: float
    ndcg: float
    context_precision: float
    context_recall: float
    k: int
    num_queries: int
    faithfulness_score: float | None = None
    faithfulness_method: str | None = None
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvaluationRun":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class AggregatedMetrics:
    """Averages across a tenant's recorded runs, plus the latest run."""

    hit_rate: float
    mrr: float
    ndcg: float
    context_precision: float
    context_recall: float
    faithfulness_score: float | None
    k: int
    num_queries: int
    num_runs: int
    last_run_at: float


class EvaluationStore:
    """Append-only, per-tenant store of evaluation runs backed by Redis."""

    def __init__(self, redis_client: RedisClient | None = None) -> None:
        self._redis: RedisClient | None = redis_client

    @property
    def redis(self) -> RedisClient:
        if self._redis is None:
            from redis.asyncio import Redis

            self._redis = Redis.from_url(settings.REDIS_URL)
        return self._redis

    @staticmethod
    def _key(tenant_id: str) -> str:
        return f"ragEval:runs:{tenant_id}"

    async def record_run(self, tenant_id: str, run: EvaluationRun) -> None:
        """Persist one run. Never raises — telemetry must not break the API."""
        key = self._key(tenant_id)
        try:
            await self.redis.lpush(key, json.dumps(run.to_dict()))
            await self.redis.ltrim(key, 0, MAX_RUNS_PER_TENANT - 1)
            await self.redis.expire(key, RUN_TTL_SECONDS)
        except Exception as e:
            logger.error(
                "Failed to persist evaluation run", tenant_id=tenant_id, error=str(e)
            )

    async def list_runs(self, tenant_id: str, limit: int = MAX_RUNS_PER_TENANT) -> list[EvaluationRun]:
        """Return recorded runs, newest first. Empty list when none exist."""
        try:
            raw = await self.redis.lrange(self._key(tenant_id), 0, limit - 1)
        except Exception as e:
            logger.error(
                "Failed to read evaluation runs", tenant_id=tenant_id, error=str(e)
            )
            return []

        runs: list[EvaluationRun] = []
        for item in raw or []:
            try:
                payload = json.loads(item)
                runs.append(EvaluationRun.from_dict(payload))
            except Exception:
                logger.warning("Skipping corrupt evaluation run record")
        return runs

    async def aggregate(
        self, tenant_id: str, limit: int = MAX_RUNS_PER_TENANT
    ) -> AggregatedMetrics | None:
        """
        Average the tenant's recorded runs. Returns ``None`` when the tenant has
        never run an evaluation, so callers can report "no data" honestly.
        """
        runs = await self.list_runs(tenant_id, limit)
        if not runs:
            return None

        n = len(runs)
        faith = [r.faithfulness_score for r in runs if r.faithfulness_score is not None]
        latest = runs[0]

        return AggregatedMetrics(
            hit_rate=sum(r.hit_rate for r in runs) / n,
            mrr=sum(r.mrr for r in runs) / n,
            ndcg=sum(r.ndcg for r in runs) / n,
            context_precision=sum(r.context_precision for r in runs) / n,
            context_recall=sum(r.context_recall for r in runs) / n,
            faithfulness_score=(sum(faith) / len(faith)) if faith else None,
            k=latest.k,
            num_queries=sum(r.num_queries for r in runs),
            num_runs=n,
            last_run_at=latest.created_at,
        )


evaluation_store = EvaluationStore()
