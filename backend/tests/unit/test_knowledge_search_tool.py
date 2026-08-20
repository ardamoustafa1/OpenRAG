from unittest.mock import AsyncMock, patch

import pytest

from app.tools.base import KnowledgeSearchTool

pytestmark = pytest.mark.asyncio


def test_input_schema_requires_query():
    tool = KnowledgeSearchTool(tenant_id="t1", collection_id="c1", collection_ids=None)
    schema = tool.get_input_schema()
    assert schema["required"] == ["query"]
    assert "query" in schema["properties"]


async def test_run_uses_single_collection_retrieve():
    tool = KnowledgeSearchTool(tenant_id="t1", collection_id="c1", collection_ids=None)
    fake_retrieve = AsyncMock(
        return_value=[{"id": "a", "payload": {"text": "Pricing starts at $99."}}]
    )

    with patch("app.rag.retrieval.retriever.retrieve", fake_retrieve):
        result = await tool.run(query="what is the price")

    fake_retrieve.assert_awaited_once_with(
        query="what is the price", tenant_id="t1", collection_id="c1"
    )
    assert "Pricing starts at $99." in result


async def test_run_uses_multi_collection_retrieve_when_collection_ids_given():
    tool = KnowledgeSearchTool(
        tenant_id="t1", collection_id=None, collection_ids=["c1", "c2"]
    )
    fake_retrieve_multi = AsyncMock(
        return_value=[{"id": "a", "payload": {"text": "hit"}}]
    )

    with patch("app.rag.retrieval.retriever.retrieve_multi", fake_retrieve_multi):
        result = await tool.run(query="q")

    fake_retrieve_multi.assert_awaited_once_with(
        query="q", tenant_id="t1", collection_ids=["c1", "c2"]
    )
    assert "hit" in result


async def test_run_without_any_collection_returns_error_string():
    tool = KnowledgeSearchTool(tenant_id="t1", collection_id=None, collection_ids=None)
    result = await tool.run(query="q")
    assert "no knowledge base collection" in result.lower()


async def test_run_returns_friendly_message_on_empty_results():
    tool = KnowledgeSearchTool(tenant_id="t1", collection_id="c1", collection_ids=None)
    with patch("app.rag.retrieval.retriever.retrieve", AsyncMock(return_value=[])):
        result = await tool.run(query="q")
    assert "no relevant results" in result.lower()


async def test_run_handles_retrieval_errors_gracefully():
    tool = KnowledgeSearchTool(tenant_id="t1", collection_id="c1", collection_ids=None)
    with patch(
        "app.rag.retrieval.retriever.retrieve",
        AsyncMock(side_effect=RuntimeError("qdrant down")),
    ):
        result = await tool.run(query="q")
    assert "error" in result.lower()
