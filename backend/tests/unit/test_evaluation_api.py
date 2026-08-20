"""Tests for the RAG evaluation API — proving it reports measured data only.

The regression these guard: /evaluation/metrics and /evaluation/run used to
return hardcoded constants (hit_rate 0.942, faithfulness 0.92, ...) regardless
of input or history.
"""

import uuid

import pytest
from fastapi import HTTPException

from app.api.v1 import evaluation as eval_api
from app.rag.evaluation_store import EvaluationRun, EvaluationStore


class FakeRedis:
    """Minimal in-memory stand-in for the Redis list operations we use."""

    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}
        self.expires: dict[str, int] = {}
        self.fail = False

    async def lpush(self, key, value):
        if self.fail:
            raise ConnectionError("redis down")
        self.lists.setdefault(key, []).insert(0, value)

    async def ltrim(self, key, start, end):
        if key in self.lists:
            self.lists[key] = self.lists[key][start : end + 1]

    async def expire(self, key, ttl):
        self.expires[key] = ttl

    async def lrange(self, key, start, end):
        if self.fail:
            raise ConnectionError("redis down")
        return self.lists.get(key, [])[start : end + 1]


@pytest.fixture
def store():
    return EvaluationStore(redis_client=FakeRedis())


@pytest.fixture
def patched_store(monkeypatch, store):
    monkeypatch.setattr(eval_api, "evaluation_store", store)
    return store


def _case(query="q", ranked=None, relevant=None, **kw):
    return eval_api.TestCase(
        query=query,
        ranked_ids=ranked if ranked is not None else ["a", "b"],
        relevant_ids=relevant if relevant is not None else ["a"],
        **kw,
    )


# ─── /evaluation/run ───────────────────────────────────────────────────────────


async def test_run_computes_real_retrieval_metrics(
    patched_store, mock_current_user, monkeypatch
):
    payload = eval_api.RunEvaluationRequest(
        k=2,
        cases=[
            _case(ranked=["a", "b"], relevant=["a"]),
            _case(ranked=["x", "y"], relevant=["a"]),  # complete miss
        ],
    )
    result = await eval_api.run_evaluation(payload, current_user=mock_current_user)

    # One perfect hit, one total miss → hit_rate 0.5, not a constant.
    assert result["hit_rate"] == 0.5
    assert result["mrr"] == 0.5
    assert result["num_queries"] == 2
    # precision@2 for case 1 = 1/2, case 2 = 0 → 0.25
    assert result["context_precision"] == 0.25
    # recall for case 1 = 1.0, case 2 = 0.0 → 0.5
    assert result["context_recall"] == 0.5


async def test_run_metrics_change_with_input(patched_store, mock_current_user):
    """The old hardcoded impl returned identical numbers for any input."""
    good = await eval_api.run_evaluation(
        eval_api.RunEvaluationRequest(k=3, cases=[_case(ranked=["a"], relevant=["a"])]),
        current_user=mock_current_user,
    )
    bad = await eval_api.run_evaluation(
        eval_api.RunEvaluationRequest(k=3, cases=[_case(ranked=["z"], relevant=["a"])]),
        current_user=mock_current_user,
    )
    assert good["hit_rate"] == 1.0
    assert bad["hit_rate"] == 0.0
    assert good["context_precision"] != bad["context_precision"]


async def test_run_rejects_empty_case_list(patched_store, mock_current_user):
    with pytest.raises(HTTPException) as exc:
        await eval_api.run_evaluation(
            eval_api.RunEvaluationRequest(k=5, cases=[]),
            current_user=mock_current_user,
        )
    assert exc.value.status_code == 400


async def test_run_without_answers_reports_null_faithfulness(
    patched_store, mock_current_user
):
    result = await eval_api.run_evaluation(
        eval_api.RunEvaluationRequest(k=2, cases=[_case()]),
        current_user=mock_current_user,
    )
    assert result["faithfulness_score"] is None
    assert result["faithfulness_method"] is None
    assert "Faithfulness not measured" in result["detail"]


async def test_run_computes_faithfulness_with_heuristic(
    patched_store, mock_current_user
):
    grounded = _case(
        answer="The annual revenue reported for the fiscal year was twelve million euros.",
        contexts=[
            "The annual revenue reported for the fiscal year was twelve million euros."
        ],
    )
    result = await eval_api.run_evaluation(
        eval_api.RunEvaluationRequest(k=2, cases=[grounded], use_llm_judge=False),
        current_user=mock_current_user,
    )
    assert result["faithfulness_method"] == "heuristic"
    assert result["faithfulness_score"] == 1.0


async def test_run_faithfulness_penalizes_ungrounded_answer(
    patched_store, mock_current_user
):
    hallucinated = _case(
        answer="Quarterly profits tripled after the acquisition of the Berlin subsidiary.",
        contexts=["The weather in Istanbul is mild throughout the autumn months."],
    )
    result = await eval_api.run_evaluation(
        eval_api.RunEvaluationRequest(k=2, cases=[hallucinated], use_llm_judge=False),
        current_user=mock_current_user,
    )
    assert result["faithfulness_score"] == 0.0


async def test_run_persists_the_run(patched_store, mock_current_user):
    await eval_api.run_evaluation(
        eval_api.RunEvaluationRequest(k=2, cases=[_case()]),
        current_user=mock_current_user,
    )
    runs = await patched_store.list_runs(str(mock_current_user.tenant_id))
    assert len(runs) == 1
    assert runs[0].num_queries == 1


# ─── /evaluation/metrics ───────────────────────────────────────────────────────


async def test_metrics_reports_no_data_when_never_run(patched_store, mock_current_user):
    result = await eval_api.get_latest_metrics(current_user=mock_current_user)
    assert result["status"] == "no_data"
    assert result["num_queries"] == 0
    assert result["num_runs"] == 0
    assert result["hit_rate"] is None
    assert result["faithfulness_score"] is None
    assert result["context_precision"] is None


async def test_metrics_aggregates_recorded_runs(patched_store, mock_current_user):
    tenant_id = str(mock_current_user.tenant_id)
    await patched_store.record_run(
        tenant_id,
        EvaluationRun(
            hit_rate=1.0,
            mrr=1.0,
            ndcg=1.0,
            context_precision=0.8,
            context_recall=0.6,
            k=10,
            num_queries=5,
            faithfulness_score=0.9,
        ),
    )
    await patched_store.record_run(
        tenant_id,
        EvaluationRun(
            hit_rate=0.0,
            mrr=0.0,
            ndcg=0.0,
            context_precision=0.4,
            context_recall=0.2,
            k=10,
            num_queries=5,
            faithfulness_score=0.5,
        ),
    )

    result = await eval_api.get_latest_metrics(current_user=mock_current_user)
    assert result["status"] == "ok"
    assert result["hit_rate"] == 0.5
    assert result["context_precision"] == pytest.approx(0.6)
    assert result["context_recall"] == pytest.approx(0.4)
    assert result["faithfulness_score"] == 0.7
    assert result["num_runs"] == 2
    assert result["num_queries"] == 10


async def test_metrics_is_tenant_scoped(patched_store, mock_current_user):
    await patched_store.record_run(
        "some-other-tenant",
        EvaluationRun(
            hit_rate=1.0,
            mrr=1.0,
            ndcg=1.0,
            context_precision=1.0,
            context_recall=1.0,
            k=10,
            num_queries=99,
        ),
    )
    result = await eval_api.get_latest_metrics(current_user=mock_current_user)
    assert result["status"] == "no_data"


async def test_metrics_never_returns_the_old_hardcoded_baseline(
    patched_store, mock_current_user
):
    result = await eval_api.get_latest_metrics(current_user=mock_current_user)
    assert result["hit_rate"] != 0.942
    assert result["mrr"] != 0.885
    assert result["num_queries"] != 150


# ─── EvaluationStore ───────────────────────────────────────────────────────────


async def test_store_trims_to_max_runs(store, monkeypatch):
    monkeypatch.setattr("app.rag.evaluation_store.MAX_RUNS_PER_TENANT", 3)
    for i in range(6):
        await store.record_run(
            "t1",
            EvaluationRun(
                hit_rate=i / 10,
                mrr=0.0,
                ndcg=0.0,
                context_precision=0.0,
                context_recall=0.0,
                k=10,
                num_queries=1,
            ),
        )
    runs = await store.list_runs("t1")
    assert len(runs) == 3
    # Newest first
    assert runs[0].hit_rate == 0.5


async def test_store_survives_redis_failure(store):
    store._redis.fail = True
    await store.record_run(
        "t1",
        EvaluationRun(
            hit_rate=1.0,
            mrr=1.0,
            ndcg=1.0,
            context_precision=1.0,
            context_recall=1.0,
            k=10,
            num_queries=1,
        ),
    )  # must not raise
    assert await store.list_runs("t1") == []
    assert await store.aggregate("t1") is None


async def test_store_skips_corrupt_records(store):
    valid = EvaluationRun(
        hit_rate=1.0,
        mrr=1.0,
        ndcg=1.0,
        context_precision=1.0,
        context_recall=1.0,
        k=10,
        num_queries=1,
    )
    import json as _json

    store._redis.lists["ragEval:runs:t1"] = [
        "{not json",  # unparseable
        '{"hit_rate": 1.0}',  # parseable but missing required fields
        _json.dumps(valid.to_dict()),
    ]
    runs = await store.list_runs("t1")
    assert len(runs) == 1
    assert runs[0] == valid


async def test_store_ignores_unknown_fields(store):
    """Forward-compatible decode: a field added by a newer version is dropped."""
    payload = EvaluationRun(
        hit_rate=1.0,
        mrr=0.5,
        ndcg=0.5,
        context_precision=0.5,
        context_recall=0.5,
        k=10,
        num_queries=1,
    ).to_dict()
    payload["totally_unknown_field"] = 7

    run = EvaluationRun.from_dict(payload)
    assert run.hit_rate == 1.0
    assert run.mrr == 0.5
    assert not hasattr(run, "totally_unknown_field")


async def test_store_lazily_builds_a_redis_client(monkeypatch):
    created = {}

    class DummyRedis:
        @classmethod
        def from_url(cls, url):
            created["url"] = url
            return "client"

    import app.rag.evaluation_store as mod

    monkeypatch.setattr("redis.asyncio.Redis", DummyRedis)
    s = mod.EvaluationStore()
    assert s.redis == "client"
    assert "url" in created


async def test_aggregate_handles_runs_without_faithfulness(store):
    await store.record_run(
        "t1",
        EvaluationRun(
            hit_rate=1.0,
            mrr=1.0,
            ndcg=1.0,
            context_precision=1.0,
            context_recall=1.0,
            k=5,
            num_queries=2,
            faithfulness_score=None,
        ),
    )
    agg = await store.aggregate("t1")
    assert agg is not None
    assert agg.faithfulness_score is None
    assert agg.num_runs == 1
    assert agg.k == 5


def test_evaluation_run_roundtrip():
    run = EvaluationRun(
        hit_rate=0.1,
        mrr=0.2,
        ndcg=0.3,
        context_precision=0.4,
        context_recall=0.5,
        k=7,
        num_queries=3,
        faithfulness_score=0.6,
        faithfulness_method="heuristic",
    )
    assert EvaluationRun.from_dict(run.to_dict()) == run


def test_unique_tenant_ids_are_distinct():
    """Guard the fixture assumption that tenant ids differ per user object."""
    assert uuid.UUID(str(uuid.uuid4())) != uuid.UUID(str(uuid.uuid4()))
