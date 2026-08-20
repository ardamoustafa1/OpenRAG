from unittest.mock import AsyncMock, patch

import pytest

from app.rag.corrective import CorrectiveRetriever

pytestmark = pytest.mark.asyncio


def _chunk(cid: str, rerank: float | None = None):
    c = {"id": cid, "payload": {"text": f"text {cid}", "document_name": "d"}}
    if rerank is not None:
        c["rerank_score"] = rerank
    return c


def test_is_relational_detects_why_how_english_and_turkish():
    assert CorrectiveRetriever._is_relational("Why did the policy change?")
    assert CorrectiveRetriever._is_relational("Bu karar neden alındı?")
    assert CorrectiveRetriever._is_relational("How does X affect Y?")
    assert not CorrectiveRetriever._is_relational("What is the capital?")


def test_confidence_uses_top_rerank_score():
    reranked = [_chunk("a", 0.8), _chunk("b", 0.4)]
    assert CorrectiveRetriever._confidence(reranked) == 0.8


def test_confidence_none_when_no_rerank_scores():
    reranked = [_chunk("a"), _chunk("b")]
    assert CorrectiveRetriever._confidence(reranked) is None


async def test_strong_retrieval_no_correction(monkeypatch):
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_ENABLED", True)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_MIN_SCORE", 0.35)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_GRAPH_ENABLED", False)
    cr = CorrectiveRetriever()

    with (
        patch.object(
            cr, "_retrieve_and_rank", new=AsyncMock(return_value=[_chunk("a", 0.9)])
        ),
        patch(
            "app.rag.corrective.context_builder.build_context",
            return_value=([{"id": "a"}], "ctx"),
        ),
        patch("app.rag.corrective.citation_service.format_sources", return_value=[]),
    ):
        outcome = await cr.run("what is X", "t1", "c1")

    assert outcome.confidence == 0.9
    assert outcome.actions == []
    assert outcome.abstain is False


async def test_weak_retrieval_triggers_rewrite_retry(monkeypatch):
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_ENABLED", True)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_MIN_SCORE", 0.35)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_ABSTAIN_SCORE", 0.15)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_GRAPH_ENABLED", False)
    cr = CorrectiveRetriever()

    # First retrieval weak (0.2), retry strong (0.7)
    ranks = [[_chunk("a", 0.2)], [_chunk("b", 0.7)]]

    async def fake_rank(*args, **kwargs):
        return ranks.pop(0)

    with (
        patch.object(cr, "_retrieve_and_rank", new=fake_rank),
        patch(
            "app.rag.corrective.query_understanding.expand_query",
            new=AsyncMock(return_value=["rewritten query"]),
        ),
        patch(
            "app.rag.corrective.context_builder.build_context",
            return_value=([{"id": "b"}], "ctx"),
        ),
        patch("app.rag.corrective.citation_service.format_sources", return_value=[]),
    ):
        outcome = await cr.run("vague", "t1", "c1")

    assert "query_rewrite_retry" in outcome.actions
    assert outcome.confidence == 0.7
    assert outcome.abstain is False


async def test_persistently_weak_retrieval_abstains(monkeypatch):
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_ENABLED", True)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_MIN_SCORE", 0.35)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_ABSTAIN_SCORE", 0.15)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_GRAPH_ENABLED", False)
    cr = CorrectiveRetriever()

    async def fake_rank(*args, **kwargs):
        return [_chunk("a", 0.1)]  # always weak

    with (
        patch.object(cr, "_retrieve_and_rank", new=fake_rank),
        patch(
            "app.rag.corrective.query_understanding.expand_query",
            new=AsyncMock(return_value=["rewritten"]),
        ),
        patch(
            "app.rag.corrective.context_builder.build_context",
            return_value=([], "ctx"),
        ),
        patch("app.rag.corrective.citation_service.format_sources", return_value=[]),
    ):
        outcome = await cr.run("nonsense", "t1", "c1")

    assert outcome.abstain is True
    assert "abstain_low_confidence" in outcome.actions


async def test_retrieve_and_rank_calls_single_collection_retrieve(monkeypatch):
    """Regression: retriever.retrieve() must be called with only the kwargs
    it actually accepts (no stray `collection_ids`)."""
    monkeypatch.setattr("app.rag.corrective.settings.RAG_GRAPH_ENABLED", False)
    cr = CorrectiveRetriever()

    fake_retrieve = AsyncMock(return_value=[_chunk("a", 0.5)])
    with (
        patch("app.rag.corrective.retriever.retrieve", new=fake_retrieve),
        patch(
            "app.rag.corrective.reranker.arerank",
            new=AsyncMock(side_effect=lambda query, retrieved_chunks, top_k: retrieved_chunks),
        ),
    ):
        result = await cr._retrieve_and_rank("q", "t1", "c1", None, None)

    fake_retrieve.assert_awaited_once_with(query="q", tenant_id="t1", collection_id="c1")
    assert result == [_chunk("a", 0.5)]


async def test_retrieve_and_rank_uses_multi_when_collection_ids_given(monkeypatch):
    monkeypatch.setattr("app.rag.corrective.settings.RAG_GRAPH_ENABLED", False)
    cr = CorrectiveRetriever()

    fake_multi = AsyncMock(return_value=[_chunk("a", 0.5)])
    with (
        patch("app.rag.corrective.retriever.retrieve_multi", new=fake_multi),
        patch(
            "app.rag.corrective.reranker.arerank",
            new=AsyncMock(side_effect=lambda query, retrieved_chunks, top_k: retrieved_chunks),
        ),
    ):
        result = await cr._retrieve_and_rank("q", "t1", None, ["c1", "c2"], None)

    fake_multi.assert_awaited_once_with(query="q", tenant_id="t1", collection_ids=["c1", "c2"])
    assert result == [_chunk("a", 0.5)]


async def test_retrieve_and_rank_requires_a_collection(monkeypatch):
    cr = CorrectiveRetriever()
    with pytest.raises(ValueError):
        await cr._retrieve_and_rank("q", "t1", None, None, None)


async def test_graph_expand_uses_retrieve_points_with_collection_name(monkeypatch):
    """Regression: vector_store has no `get_points` — graph expansion must
    call `retrieve_points(collection_name, point_ids)`."""
    cr = CorrectiveRetriever()

    with (
        patch(
            "app.rag.corrective.graph_service.neighbor_point_ids",
            new=AsyncMock(return_value=["n1"]),
        ),
        patch(
            "app.rag.corrective.vector_store._collection_name",
            return_value="tenant_t1_col_c1",
        ),
        patch(
            "app.rag.corrective.vector_store.retrieve_points",
            new=AsyncMock(return_value=[{"id": "n1", "payload": {"text": "neighbor"}}]),
        ) as fake_retrieve_points,
    ):
        result = await cr._graph_expand([_chunk("a")], "t1", "c1", db=object())

    fake_retrieve_points.assert_awaited_once_with("tenant_t1_col_c1", ["n1"])
    ids = {c["id"] for c in result}
    assert ids == {"a", "n1"}


async def test_no_grading_when_reranker_disabled(monkeypatch):
    """Confidence None (no rerank scores) → CRAG skipped, no false abstain."""
    monkeypatch.setattr("app.rag.corrective.settings.RAG_CRAG_ENABLED", True)
    monkeypatch.setattr("app.rag.corrective.settings.RAG_GRAPH_ENABLED", False)
    cr = CorrectiveRetriever()

    with (
        patch.object(
            cr, "_retrieve_and_rank", new=AsyncMock(return_value=[_chunk("a")])
        ),
        patch(
            "app.rag.corrective.context_builder.build_context",
            return_value=([{"id": "a"}], "ctx"),
        ),
        patch("app.rag.corrective.citation_service.format_sources", return_value=[]),
    ):
        outcome = await cr.run("query", "t1", "c1")

    assert outcome.confidence is None
    assert outcome.abstain is False
    assert outcome.actions == []
