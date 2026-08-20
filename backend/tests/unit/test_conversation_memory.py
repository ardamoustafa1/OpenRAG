from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.rag.conversation_memory import conversation_memory

pytestmark = pytest.mark.asyncio


def _llm_response(text: str) -> MagicMock:
    resp = MagicMock()
    resp.choices = [MagicMock(message=MagicMock(content=text))]
    return resp


async def test_update_summary_returns_existing_when_nothing_dropped():
    result = await conversation_memory.update_summary("prior summary", [], "t1")
    assert result == "prior summary"


async def test_update_summary_calls_llm_and_returns_new_summary():
    with patch(
        "app.rag.conversation_memory.llm_client.achat",
        new=AsyncMock(return_value=_llm_response("Alice asked about pricing.")),
    ) as fake_achat:
        result = await conversation_memory.update_summary(
            None, [{"role": "user", "content": "What's the price?"}], "t1"
        )

    assert result == "Alice asked about pricing."
    fake_achat.assert_awaited_once()


async def test_update_summary_falls_back_to_existing_on_failure():
    with patch(
        "app.rag.conversation_memory.llm_client.achat",
        new=AsyncMock(side_effect=RuntimeError("proxy down")),
    ):
        result = await conversation_memory.update_summary(
            "prior summary", [{"role": "user", "content": "hi"}], "t1"
        )

    assert result == "prior summary"


def test_split_for_budget_returns_only_dropped_messages():
    messages = [{"role": "user", "content": f"m{i}"} for i in range(5)]
    kept = [messages[0], messages[3], messages[4]]

    dropped = conversation_memory.split_for_budget(messages, kept)

    assert dropped == [messages[1], messages[2]]


def test_inject_summary_noop_when_no_summary():
    messages = [{"role": "user", "content": "hi"}]
    assert conversation_memory.inject_summary(messages, None) is messages


def test_inject_summary_prepends_after_system_message():
    messages = [
        {"role": "system", "content": "You are helpful."},
        {"role": "user", "content": "hi"},
    ]

    result = conversation_memory.inject_summary(messages, "earlier context")

    assert result[0] == messages[0]
    assert result[1]["role"] == "system"
    assert "earlier context" in result[1]["content"]
    assert result[2] == messages[1]


def test_inject_summary_prepends_when_no_system_message():
    messages = [{"role": "user", "content": "hi"}]

    result = conversation_memory.inject_summary(messages, "earlier context")

    assert result[0]["role"] == "system"
    assert result[1] == messages[0]
