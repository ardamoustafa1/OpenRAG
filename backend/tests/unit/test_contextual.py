from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.rag.contextual import ContextualEnricher

pytestmark = pytest.mark.asyncio


def _llm(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


async def test_disabled_flag_falls_back_to_raw_text(monkeypatch):
    monkeypatch.setattr("app.rag.contextual.settings.RAG_CONTEXTUAL_ENABLED", False)
    enricher = ContextualEnricher()
    chunks = [{"text": "Revenue grew 3%."}]

    result = await enricher.enrich_chunks(chunks, "tenant-1")

    assert result[0]["contextualized_text"] == "Revenue grew 3%."
    assert "context" not in result[0]


async def test_prepends_situating_context(monkeypatch):
    monkeypatch.setattr("app.rag.contextual.settings.RAG_CONTEXTUAL_ENABLED", True)
    enricher = ContextualEnricher()
    chunks = [{"text": "Revenue grew 3%."}]

    with patch(
        "app.rag.contextual.llm_client.achat",
        new=AsyncMock(return_value=_llm("From the Q3 financial report.")),
    ):
        result = await enricher.enrich_chunks(chunks, "tenant-1")

    assert result[0]["context"] == "From the Q3 financial report."
    assert result[0]["contextualized_text"] == (
        "From the Q3 financial report.\n\nRevenue grew 3%."
    )


async def test_llm_failure_falls_back_gracefully(monkeypatch):
    monkeypatch.setattr("app.rag.contextual.settings.RAG_CONTEXTUAL_ENABLED", True)
    enricher = ContextualEnricher()
    chunks = [{"text": "Revenue grew 3%."}]

    with patch(
        "app.rag.contextual.llm_client.achat",
        new=AsyncMock(side_effect=RuntimeError("model down")),
    ):
        result = await enricher.enrich_chunks(chunks, "tenant-1")

    # Ingestion must not break — chunk indexed without situating context
    assert result[0]["contextualized_text"] == "Revenue grew 3%."
    assert result[0]["context"] == ""


async def test_overview_is_bounded(monkeypatch):
    monkeypatch.setattr("app.rag.contextual.settings.RAG_CONTEXTUAL_MAX_DOC_CHARS", 50)
    enricher = ContextualEnricher()
    chunks = [{"text": "A" * 100}, {"text": "B" * 100}]

    overview = enricher._document_overview(chunks)
    assert len(overview) <= 50


async def test_empty_chunk_text_gets_no_context(monkeypatch):
    monkeypatch.setattr("app.rag.contextual.settings.RAG_CONTEXTUAL_ENABLED", True)
    enricher = ContextualEnricher()
    chunks = [{"text": "   "}]

    with patch("app.rag.contextual.llm_client.achat", new=AsyncMock()) as mock_chat:
        result = await enricher.enrich_chunks(chunks, "tenant-1")

    mock_chat.assert_not_awaited()
    assert result[0]["contextualized_text"] == "   "
