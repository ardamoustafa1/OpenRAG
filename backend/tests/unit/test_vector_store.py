from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.rag.vector_store import VectorStoreService

pytestmark = pytest.mark.asyncio


async def test_vector_store_upsert():
    with patch("app.rag.vector_store.AsyncQdrantClient") as mock_client_cls:
        mock_client = mock_client_cls.return_value
        mock_client.collection_exists = AsyncMock(return_value=True)
        mock_client.upsert = AsyncMock()

        vs = VectorStoreService()
        chunks = [
            {"id": "uuid1", "embedding": [0.1, 0.2], "payload": {"text": "hello"}},
            {"id": "uuid2", "embedding": [0.3, 0.4], "payload": {"text": "world"}},
        ]

        await vs.upsert_chunks("tenant1", "collection1", chunks)

        mock_client.collection_exists.assert_awaited_once()
        mock_client.upsert.assert_awaited_once()


async def test_vector_store_creates_missing_collection():
    with patch("app.rag.vector_store.AsyncQdrantClient") as mock_client_cls:
        mock_client = mock_client_cls.return_value
        mock_client.collection_exists = AsyncMock(return_value=False)
        mock_client.create_collection = AsyncMock()
        mock_client.create_payload_index = AsyncMock()

        vs = VectorStoreService()
        await vs.ensure_collection("tenant1", "collection1", vector_size=2)

        mock_client.create_collection.assert_awaited_once()
        mock_client.create_payload_index.assert_awaited_once()


# ─── Visual / page-image companion collection ────────────────────────────────


def _store(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.collection_exists = AsyncMock(return_value=False)
    mock_client.create_collection = AsyncMock()
    mock_client.create_payload_index = AsyncMock()
    mock_client.upsert = AsyncMock()
    mock_client.delete = AsyncMock()
    return VectorStoreService(), mock_client


async def test_visual_collection_name_is_text_collection_plus_suffix():
    with patch("app.rag.vector_store.AsyncQdrantClient"):
        vs = VectorStoreService()
        text = vs._collection_name("t1", "c1")
        assert vs._visual_collection_name("t1", "c1") == f"{text}_visual"


async def test_ensure_page_collection_uses_multivector_when_supported():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        with patch.object(
            VectorStoreService, "supports_multivector", staticmethod(lambda: True)
        ):
            name = await vs.ensure_page_collection("t1", "c1", vector_size=128)

        assert name.endswith("_visual")
        client.create_collection.assert_awaited_once()
        params = client.create_collection.call_args.kwargs["vectors_config"]
        assert params.size == 128
        assert params.multivector_config is not None
        client.create_payload_index.assert_awaited_once()


async def test_ensure_page_collection_without_multivector_support():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        with patch.object(
            VectorStoreService, "supports_multivector", staticmethod(lambda: False)
        ):
            await vs.ensure_page_collection("t1", "c1", vector_size=64)

        params = client.create_collection.call_args.kwargs["vectors_config"]
        assert params.size == 64
        assert getattr(params, "multivector_config", None) is None


async def test_ensure_page_collection_skips_existing():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        client.collection_exists = AsyncMock(return_value=True)
        await vs.ensure_page_collection("t1", "c1", vector_size=8)
        client.create_collection.assert_not_awaited()


async def test_upsert_page_vectors_multivector_preserved():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        pages = [
            {
                "embedding": [[0.1, 0.2], [0.3, 0.4]],
                "document_id": "doc1",
                "page_number": 1,
            }
        ]
        with patch.object(
            VectorStoreService, "supports_multivector", staticmethod(lambda: True)
        ):
            await vs.upsert_page_vectors("t1", "c1", pages)

        points = client.upsert.call_args.kwargs["points"]
        assert len(points) == 1
        assert points[0].vector == [[0.1, 0.2], [0.3, 0.4]]
        assert points[0].payload["document_id"] == "doc1"
        assert points[0].payload["page_number"] == 1
        assert points[0].payload["modality"] == "visual"
        # Vector size is taken from the patch dimension, not the patch count
        assert client.create_collection.call_args.kwargs["vectors_config"].size == 2


async def test_upsert_page_vectors_pools_when_multivector_unsupported():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        pages = [{"embedding": [[0.0, 2.0], [2.0, 4.0]], "document_id": "doc1"}]
        with patch.object(
            VectorStoreService, "supports_multivector", staticmethod(lambda: False)
        ):
            await vs.upsert_page_vectors("t1", "c1", pages)

        assert client.upsert.call_args.kwargs["points"][0].vector == [1.0, 3.0]


async def test_upsert_page_vectors_wraps_flat_vector_for_multivector_collection():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        pages = [{"embedding": [0.1, 0.2, 0.3], "document_id": "doc1"}]
        with patch.object(
            VectorStoreService, "supports_multivector", staticmethod(lambda: True)
        ):
            await vs.upsert_page_vectors("t1", "c1", pages)

        assert client.upsert.call_args.kwargs["points"][0].vector == [[0.1, 0.2, 0.3]]
        assert client.create_collection.call_args.kwargs["vectors_config"].size == 3


async def test_upsert_page_vectors_noop_on_empty_input():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        await vs.upsert_page_vectors("t1", "c1", [])
        client.upsert.assert_not_awaited()
        client.create_collection.assert_not_awaited()


async def test_search_page_vectors_returns_hits():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        client.collection_exists = AsyncMock(return_value=True)
        hit = MagicMock()
        hit.id = "p1"
        hit.score = 0.9
        hit.payload = {"document_id": "doc1", "page_number": 3}
        client.query_points = AsyncMock(return_value=MagicMock(points=[hit]))

        with patch.object(
            VectorStoreService, "supports_multivector", staticmethod(lambda: True)
        ):
            results = await vs.search_page_vectors("t1", "c1", [[0.1, 0.2]], limit=5)

        assert results == [
            {
                "id": "p1",
                "score": 0.9,
                "payload": {"document_id": "doc1", "page_number": 3},
            }
        ]
        kwargs = client.query_points.call_args.kwargs
        assert kwargs["collection_name"].endswith("_visual")
        assert kwargs["query"] == [[0.1, 0.2]]
        assert kwargs["limit"] == 5


async def test_search_page_vectors_pools_query_without_multivector_support():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        client.collection_exists = AsyncMock(return_value=True)
        client.query_points = AsyncMock(return_value=MagicMock(points=[]))

        with patch.object(
            VectorStoreService, "supports_multivector", staticmethod(lambda: False)
        ):
            await vs.search_page_vectors("t1", "c1", [[0.0, 2.0], [2.0, 4.0]])

        assert client.query_points.call_args.kwargs["query"] == [1.0, 3.0]


async def test_search_page_vectors_missing_collection_returns_empty():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)  # collection_exists -> False
        client.query_points = AsyncMock()
        assert await vs.search_page_vectors("t1", "c1", [[0.1]]) == []
        client.query_points.assert_not_awaited()


async def test_search_page_vectors_empty_query_returns_empty():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        client.query_points = AsyncMock()
        assert await vs.search_page_vectors("t1", "c1", []) == []
        client.query_points.assert_not_awaited()


async def test_search_page_vectors_applies_document_filter():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        client.collection_exists = AsyncMock(return_value=True)
        client.query_points = AsyncMock(return_value=MagicMock(points=[]))

        await vs.search_page_vectors("t1", "c1", [[0.1]], document_id="doc9")

        query_filter = client.query_points.call_args.kwargs["query_filter"]
        assert query_filter is not None
        assert query_filter.must[0].match.value == "doc9"


async def test_delete_pages_by_document():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)
        client.collection_exists = AsyncMock(return_value=True)
        await vs.delete_pages_by_document("t1", "c1", "doc1")
        client.delete.assert_awaited_once()
        assert client.delete.call_args.kwargs["collection_name"].endswith("_visual")


async def test_delete_pages_by_document_skips_missing_collection():
    with patch("app.rag.vector_store.AsyncQdrantClient") as cls:
        vs, client = _store(cls)  # collection_exists -> False
        await vs.delete_pages_by_document("t1", "c1", "doc1")
        client.delete.assert_not_awaited()
