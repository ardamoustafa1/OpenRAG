from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.rag.retrieval import DEFAULT_VISUAL_WEIGHT, HybridRetriever


def _results(ids: list[str]) -> list[dict]:
    return [
        {"id": doc_id, "score": 1.0 - i * 0.1, "payload": {"text": f"text {doc_id}"}}
        for i, doc_id in enumerate(ids)
    ]


def test_rrf_prefers_docs_in_multiple_lists():
    retriever = HybridRetriever(rrf_k=60)
    dense = _results(["a", "b", "c"])
    sparse = _results(["b", "d"])

    fused = retriever._reciprocal_rank_fusion([(dense, 1.0), (sparse, 1.0)])
    ids = [r["id"] for r in fused]

    # "b" appears in both lists → should outrank everything
    assert ids[0] == "b"
    assert set(ids) == {"a", "b", "c", "d"}


def test_rrf_weights_shift_ranking():
    retriever = HybridRetriever(rrf_k=60)
    dense = _results(["a"])
    sparse = _results(["b"])

    # With sparse weight much higher, sparse-only doc should win
    fused = retriever._reciprocal_rank_fusion([(dense, 0.1), (sparse, 1.0)])
    assert fused[0]["id"] == "b"

    fused = retriever._reciprocal_rank_fusion([(dense, 1.0), (sparse, 0.1)])
    assert fused[0]["id"] == "a"


def test_rrf_scores_are_monotonic():
    retriever = HybridRetriever(rrf_k=60)
    dense = _results(["a", "b", "c", "d"])

    fused = retriever._reciprocal_rank_fusion([(dense, 1.0)])
    scores = [r["rrf_score"] for r in fused]
    assert scores == sorted(scores, reverse=True)
    # Order preserved from the single input list
    assert [r["id"] for r in fused] == ["a", "b", "c", "d"]


def test_rrf_multiple_dense_lists_fusion():
    """RAG-Fusion: paraphrase lists contribute to the fused ranking."""
    retriever = HybridRetriever(rrf_k=60)
    original = _results(["a", "b"])
    paraphrase1 = _results(["c", "a"])
    paraphrase2 = _results(["a", "d"])

    fused = retriever._reciprocal_rank_fusion(
        [(original, 1.0), (paraphrase1, 1.0), (paraphrase2, 1.0), ([], 0.8)]
    )
    # "a" appears in all three lists → must rank first
    assert fused[0]["id"] == "a"


def test_rrf_visual_arm_contributes_page_hits():
    """A visual page hit joins the fusion as a third ranked list."""
    retriever = HybridRetriever(rrf_k=60)
    dense = _results(["a", "b"])
    sparse = _results(["b"])
    visual = [
        {"id": "page-1", "score": 0.8, "payload": {"modality": "visual", "page": 1}}
    ]

    fused = retriever._reciprocal_rank_fusion(
        [(dense, 1.0), (sparse, 0.8), (visual, DEFAULT_VISUAL_WEIGHT)]
    )
    ids = [r["id"] for r in fused]
    assert "page-1" in ids
    # Text hits still lead: "b" is in two text lists, visual weight is lower
    assert ids[0] == "b"
    assert ids.index("page-1") > ids.index("a")


# ─── Multimodal wiring into retrieve() ────────────────────────────────────────


def _patched_retriever(monkeypatch, multimodal: bool, visual_hits=None):
    monkeypatch.setattr("app.rag.retrieval.settings.RAG_MULTIMODAL_ENABLED", multimodal)
    monkeypatch.setattr("app.rag.retrieval.settings.RAG_MULTI_QUERY_ENABLED", False)

    retriever = HybridRetriever()
    retriever._dense_search = AsyncMock(return_value=_results(["a", "b"]))
    retriever._sparse_search = AsyncMock(return_value=_results(["b"]))
    retriever._visual_search = AsyncMock(return_value=visual_hits or [])
    return retriever


@pytest.mark.asyncio
async def test_retrieve_skips_visual_when_flag_disabled(monkeypatch):
    retriever = _patched_retriever(monkeypatch, multimodal=False)

    with (
        patch(
            "app.rag.retrieval.query_understanding.generate_hyde_embedding",
            AsyncMock(return_value=[0.1, 0.2]),
        ),
        patch("app.rag.retrieval.semantic_cache.get", AsyncMock(return_value=None)),
        patch("app.rag.retrieval.semantic_cache.set", AsyncMock()),
    ):
        results = await retriever.retrieve("q", "t1", "c1", use_hyde=False)

    # Default behaviour untouched: no visual call at all
    retriever._visual_search.assert_not_awaited()
    assert {r["id"] for r in results} == {"a", "b"}


@pytest.mark.asyncio
async def test_retrieve_fuses_visual_when_flag_enabled(monkeypatch):
    visual_hits = [
        {"id": "page-1", "score": 0.9, "payload": {"modality": "visual", "page": 1}}
    ]
    retriever = _patched_retriever(
        monkeypatch, multimodal=True, visual_hits=visual_hits
    )

    with (
        patch(
            "app.rag.retrieval.query_understanding.generate_hyde_embedding",
            AsyncMock(return_value=[0.1, 0.2]),
        ),
        patch("app.rag.retrieval.semantic_cache.get", AsyncMock(return_value=None)),
        patch("app.rag.retrieval.semantic_cache.set", AsyncMock()),
    ):
        results = await retriever.retrieve("q", "t1", "c1", use_hyde=False)

    retriever._visual_search.assert_awaited_once_with("t1", "c1", "q")
    assert "page-1" in {r["id"] for r in results}
    # Text hits are still present and still ranked ahead of the page hit
    ids = [r["id"] for r in results]
    assert ids.index("page-1") > ids.index("a")


@pytest.mark.asyncio
async def test_retrieve_survives_visual_search_failure(monkeypatch):
    retriever = _patched_retriever(monkeypatch, multimodal=True)
    retriever._visual_search = AsyncMock(side_effect=RuntimeError("no GPU"))

    with (
        patch(
            "app.rag.retrieval.query_understanding.generate_hyde_embedding",
            AsyncMock(return_value=[0.1, 0.2]),
        ),
        patch("app.rag.retrieval.semantic_cache.get", AsyncMock(return_value=None)),
        patch("app.rag.retrieval.semantic_cache.set", AsyncMock()),
    ):
        results = await retriever.retrieve("q", "t1", "c1", use_hyde=False)

    assert {r["id"] for r in results} == {"a", "b"}


@pytest.mark.asyncio
async def test_visual_search_returns_empty_when_model_unavailable():
    retriever = HybridRetriever()
    embedder = MagicMock()
    embedder.is_available = False

    with patch("app.rag.visual.visual_embedder", embedder):
        assert await retriever._visual_search("t1", "c1", "q") == []
    embedder.embed_query.assert_not_called()


@pytest.mark.asyncio
async def test_visual_search_embeds_query_and_searches_page_collection():
    retriever = HybridRetriever(top_k=7)
    embedder = MagicMock()
    embedder.is_available = True
    embedder.embed_query.return_value = [[0.1, 0.2], [0.3, 0.4]]
    hits = [{"id": "page-1", "score": 0.9, "payload": {"modality": "visual"}}]

    with (
        patch("app.rag.visual.visual_embedder", embedder),
        patch(
            "app.rag.retrieval.vector_store.search_page_vectors",
            AsyncMock(return_value=hits),
        ) as search,
    ):
        results = await retriever._visual_search("t1", "c1", "where is the diagram?")

    assert results == hits
    embedder.embed_query.assert_called_once_with("where is the diagram?")
    search.assert_awaited_once_with("t1", "c1", [[0.1, 0.2], [0.3, 0.4]], limit=7)


@pytest.mark.asyncio
async def test_visual_search_returns_empty_for_empty_query_embedding():
    retriever = HybridRetriever()
    embedder = MagicMock()
    embedder.is_available = True
    embedder.embed_query.return_value = []

    with (
        patch("app.rag.visual.visual_embedder", embedder),
        patch("app.rag.retrieval.vector_store.search_page_vectors", AsyncMock()) as s,
    ):
        assert await retriever._visual_search("t1", "c1", "q") == []
    s.assert_not_awaited()
