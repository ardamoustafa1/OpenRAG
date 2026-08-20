import json
from unittest.mock import patch

import pytest

from app.rag.generation import GenerationService


@pytest.mark.asyncio
async def test_stream_chat():
    service = GenerationService()

    # Mock the LLM client async generator
    async def mock_generator():
        yield "Hello"
        yield " World"

    with patch("app.rag.generation.llm_client.astream_chat") as mock_stream:
        mock_stream.return_value = mock_generator()

        messages = [{"role": "user", "content": "Hi"}]
        context = "Some context"
        settings = {"system_prompt": "Custom prompt"}
        sources = [{"id": "doc1", "title": "Doc 1"}]

        gen = service.stream_chat(
            model="test-model",
            messages=messages,
            context_string=context,
            tenant_settings=settings,
            tenant_id="tenant1",
            sources=sources,
        )

        chunks = [chunk async for chunk in gen]

        # Both tokens are under the flush threshold and have no sentence
        # boundary, so they arrive buffered together as one token event.
        assert len(chunks) == 3
        assert chunks[0].startswith("data: ")
        assert json.loads(chunks[0][6:].strip())["content"] == "Hello World"

        # Sources chunk
        sources_payload = json.loads(chunks[1][6:].strip())
        assert sources_payload["type"] == "sources"
        assert sources_payload["sources"] == sources

        # Done chunk
        assert chunks[2] == "data: [DONE]\n\n"


@pytest.mark.asyncio
async def test_stream_chat_flushes_on_sentence_boundary():
    service = GenerationService()

    async def mock_generator():
        yield "First sentence."
        yield "Second sentence."

    with patch("app.rag.generation.llm_client.astream_chat") as mock_stream:
        mock_stream.return_value = mock_generator()

        gen = service.stream_chat(
            model="test-model",
            messages=[{"role": "user", "content": "Hi"}],
            context_string="",
            tenant_settings={},
            tenant_id="tenant1",
            sources=[],
        )
        chunks = [chunk async for chunk in gen]

        token_events = [
            json.loads(c[6:].strip())
            for c in chunks
            if c.startswith("data: ") and '"type": "token"' in c
        ]
        # Each sentence ends with '.', so each flushes as its own event
        assert [e["content"] for e in token_events] == [
            "First sentence.",
            "Second sentence.",
        ]


@pytest.mark.asyncio
async def test_stream_chat_redacts_pii_in_output():
    service = GenerationService()

    async def mock_generator():
        yield "Contact me at john.doe@example.com for details."

    with patch("app.rag.generation.llm_client.astream_chat") as mock_stream:
        mock_stream.return_value = mock_generator()

        gen = service.stream_chat(
            model="test-model",
            messages=[{"role": "user", "content": "Hi"}],
            context_string="",
            tenant_settings={},
            tenant_id="tenant1",
            sources=[],
        )
        chunks = [chunk async for chunk in gen]

        token_events = [
            json.loads(c[6:].strip())
            for c in chunks
            if c.startswith("data: ") and '"type": "token"' in c
        ]
        full_text = "".join(e["content"] for e in token_events)
        assert "john.doe@example.com" not in full_text
        assert "REDACTED_EMAIL" in full_text
