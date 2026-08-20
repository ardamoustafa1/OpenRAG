"""Tests for LLM-as-a-judge and heuristic faithfulness scoring."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.rag import faithfulness
from app.rag.faithfulness import (
    _first_float,
    heuristic_faithfulness,
    llm_judge_faithfulness,
    score_faithfulness,
)


def _judge_reply(content):
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = content
    return response


@pytest.fixture
def mock_llm(monkeypatch):
    client = MagicMock()
    client.achat = AsyncMock()
    monkeypatch.setattr("app.llm.client.llm_client", client)
    return client


# ─── _first_float ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,expected",
    [
        ("0.85", 0.85),
        ("  0.0 ", 0.0),
        ("1", 1.0),
        ("Score: 0.42", 0.42),
        ("85", 0.85),  # percent-style reply
        ("100", 1.0),
        (".7", 0.7),
        ("", None),
        ("no numbers here", None),
        ("-0.5", None),  # out of range after parse
        ("1000", None),
    ],
)
def test_first_float_parsing(text, expected):
    assert _first_float(text) == expected


# ─── heuristic ─────────────────────────────────────────────────────────────────


def test_heuristic_fully_grounded_answer():
    text = "The quarterly revenue increased by fourteen percent year over year."
    assert heuristic_faithfulness(text, [text]) == 1.0


def test_heuristic_ungrounded_answer_scores_zero():
    score = heuristic_faithfulness(
        "The company acquired three semiconductor factories in Taiwan last spring.",
        ["Employees may request additional annual leave through the HR portal."],
    )
    assert score == 0.0


def test_heuristic_empty_answer_is_zero():
    assert heuristic_faithfulness("", ["some context"]) == 0.0
    assert heuristic_faithfulness("   ", ["some context"]) == 0.0


def test_heuristic_without_context_is_zero():
    assert heuristic_faithfulness("Some confident claim about revenue.", []) == 0.0
    assert heuristic_faithfulness("Some confident claim about revenue.", ["", ""]) == 0.0


def test_heuristic_partial_grounding_between_zero_and_one():
    contexts = ["The quarterly revenue increased by fourteen percent year over year."]
    answer = (
        "The quarterly revenue increased by fourteen percent year over year. "
        "Additionally the board approved a merger with an unrelated logistics firm."
    )
    score = heuristic_faithfulness(answer, contexts)
    assert 0.0 < score < 1.0


# ─── LLM judge ─────────────────────────────────────────────────────────────────


async def test_llm_judge_parses_score(mock_llm):
    mock_llm.achat.return_value = _judge_reply("0.73")
    score = await llm_judge_faithfulness("answer", ["context"], "tenant-1")
    assert score == 0.73
    assert mock_llm.achat.await_count == 1


async def test_llm_judge_uses_configured_model(mock_llm):
    mock_llm.achat.return_value = _judge_reply("1.0")
    await llm_judge_faithfulness("a", ["c"], "t", model="judge-model-x")
    assert mock_llm.achat.await_args.kwargs["model"] == "judge-model-x"


async def test_llm_judge_sends_context_and_answer(mock_llm):
    mock_llm.achat.return_value = _judge_reply("0.5")
    await llm_judge_faithfulness("MY ANSWER", ["MY CONTEXT"], "t")
    messages = mock_llm.achat.await_args.kwargs["messages"]
    assert messages[0]["role"] == "system"
    assert "MY ANSWER" in messages[1]["content"]
    assert "MY CONTEXT" in messages[1]["content"]


async def test_llm_judge_returns_none_on_transport_error(mock_llm):
    mock_llm.achat.side_effect = RuntimeError("proxy down")
    assert await llm_judge_faithfulness("a", ["c"], "t") is None


async def test_llm_judge_returns_none_on_unparseable_reply(mock_llm):
    mock_llm.achat.return_value = _judge_reply("I cannot determine this.")
    assert await llm_judge_faithfulness("a", ["c"], "t") is None


async def test_llm_judge_skips_empty_inputs(mock_llm):
    assert await llm_judge_faithfulness("", ["c"], "t") is None
    assert await llm_judge_faithfulness("a", [], "t") is None
    mock_llm.achat.assert_not_awaited()


# ─── score_faithfulness dispatch ───────────────────────────────────────────────


async def test_score_prefers_llm_judge(mock_llm):
    mock_llm.achat.return_value = _judge_reply("0.31")
    result = await score_faithfulness("a", ["c"], "t", use_llm=True)
    assert result.score == 0.31
    assert result.method == "llm_judge"


async def test_score_falls_back_to_heuristic_when_judge_fails(mock_llm):
    mock_llm.achat.side_effect = TimeoutError("no response")
    text = "The annual budget was approved by the supervisory board in March."
    result = await score_faithfulness(text, [text], "t", use_llm=True)
    assert result.method == "heuristic"
    assert result.score == 1.0


async def test_score_skips_judge_when_disabled(mock_llm):
    text = "The annual budget was approved by the supervisory board in March."
    result = await score_faithfulness(text, [text], "t", use_llm=False)
    assert result.method == "heuristic"
    mock_llm.achat.assert_not_awaited()


async def test_score_is_never_a_fixed_constant(mock_llm):
    """The old API returned 0.92/0.94 no matter what — verify sensitivity."""
    grounded = "The retention policy stores audit logs for seven full years."
    a = await score_faithfulness(grounded, [grounded], "t", use_llm=False)
    b = await score_faithfulness(grounded, ["Unrelated cafeteria menu."], "t", use_llm=False)
    assert a.score != b.score
    assert a.score not in (0.92, 0.94)


def test_judge_prompt_requests_bare_number():
    assert "0 and 1" in faithfulness.JUDGE_SYSTEM_PROMPT
