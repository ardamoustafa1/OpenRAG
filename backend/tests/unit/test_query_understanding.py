from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.rag.query_understanding import QueryUnderstandingService

service = QueryUnderstandingService()


def test_intent_question_default():
    assert service.classify_intent("What is the refund policy?") == "question"


def test_intent_summarize_english_and_turkish():
    assert service.classify_intent("Summarize this contract") == "summarize"
    assert service.classify_intent("Bu sözleşmeyi özetle") == "summarize"


def test_intent_compare():
    assert service.classify_intent("Compare plan A versus plan B") == "compare"
    assert service.classify_intent("İki plan arasındaki farklar neler") == "compare"


def test_intent_procedural():
    assert service.classify_intent("How do I reset my password?") == "procedural"
    assert service.classify_intent("Şifremi nasıl sıfırlarım") == "procedural"


def _llm_response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


async def test_expand_query_parses_lines_and_strips_numbering():
    with patch(
        "app.rag.query_understanding.llm_client.achat",
        new=AsyncMock(
            return_value=_llm_response(
                "1. What is the vacation policy?\n- How many days off do employees get?"
            )
        ),
    ):
        variants = await service.expand_query("annual leave rules", "tenant-1", 2)

    assert variants == [
        "What is the vacation policy?",
        "How many days off do employees get?",
    ]


async def test_expand_query_excludes_original_and_caps_count():
    with patch(
        "app.rag.query_understanding.llm_client.achat",
        new=AsyncMock(
            return_value=_llm_response(
                "annual leave rules\nvariant one\nvariant two\nvariant three"
            )
        ),
    ):
        variants = await service.expand_query("annual leave rules", "tenant-1", 2)

    assert "annual leave rules" not in variants
    assert len(variants) == 2


async def test_expand_query_returns_empty_on_llm_failure():
    with patch(
        "app.rag.query_understanding.llm_client.achat",
        new=AsyncMock(side_effect=RuntimeError("LLM down")),
    ):
        variants = await service.expand_query("test", "tenant-1", 3)

    assert variants == []


async def test_expand_query_zero_count_short_circuits():
    assert await service.expand_query("test", "tenant-1", 0) == []
