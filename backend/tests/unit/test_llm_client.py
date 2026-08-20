"""Tests for the LiteLLM proxy wrapper (app/llm/client.py)."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.llm.client import LITELLM_PROXY_URL, LLMClient


@pytest.fixture
def client():
    return LLMClient()


def _chunk(content):
    chunk = MagicMock()
    chunk.choices = [MagicMock()]
    chunk.choices[0].delta.content = content
    return chunk


class _AsyncIter:
    def __init__(self, items):
        self._items = list(items)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._items:
            raise StopAsyncIteration
        return self._items.pop(0)


# ─── alist_models ──────────────────────────────────────────────────────────────


def _mock_http_get(json_body=None, status_code=200, raises=None):
    """Patch httpx.AsyncClient so .get() returns a canned response."""
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = json_body

    if status_code >= 400:
        response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "boom", request=MagicMock(), response=MagicMock()
        )
    else:
        response.raise_for_status.return_value = None

    instance = MagicMock()
    instance.get = AsyncMock(side_effect=raises, return_value=response)
    instance.__aenter__ = AsyncMock(return_value=instance)
    instance.__aexit__ = AsyncMock(return_value=False)
    return patch("app.llm.client.httpx.AsyncClient", return_value=instance), instance


async def test_alist_models_returns_proxy_models(client):
    body = {"data": [{"id": "mistral-small"}, {"id": "custom-tenant-model"}]}
    ctx, instance = _mock_http_get(body)
    with ctx:
        models = await client.alist_models()

    assert models == body["data"]
    called_url = instance.get.await_args.args[0]
    assert called_url == f"{LITELLM_PROXY_URL}/v1/models"


async def test_alist_models_is_not_the_old_hardcoded_list(client):
    """Regression: the old impl returned 3 fixed ids without any network call."""
    ctx, _ = _mock_http_get({"data": [{"id": "only-one-real-model"}]})
    with ctx:
        models = await client.alist_models()
    assert [m["id"] for m in models] == ["only-one-real-model"]


async def test_alist_models_sends_auth_header(client):
    ctx, instance = _mock_http_get({"data": []})
    with ctx:
        await client.alist_models()
    headers = instance.get.await_args.kwargs["headers"]
    assert headers["Authorization"].startswith("Bearer ")


async def test_alist_models_raises_when_proxy_unreachable(client):
    ctx, _ = _mock_http_get(raises=httpx.ConnectError("refused"))
    with ctx, pytest.raises(httpx.ConnectError):
        await client.alist_models()


async def test_alist_models_raises_on_http_error_status(client):
    ctx, _ = _mock_http_get({"data": []}, status_code=500)
    with ctx, pytest.raises(httpx.HTTPStatusError):
        await client.alist_models()


async def test_alist_models_raises_on_unexpected_payload(client):
    ctx, _ = _mock_http_get({"models": ["a"]})
    with ctx, pytest.raises(ValueError):
        await client.alist_models()


async def test_alist_models_raises_on_non_dict_body(client):
    ctx, _ = _mock_http_get(["a", "b"])
    with ctx, pytest.raises(ValueError):
        await client.alist_models()


async def test_alist_models_filters_non_dict_entries(client):
    ctx, _ = _mock_http_get({"data": [{"id": "ok"}, "garbage", None]})
    with ctx:
        models = await client.alist_models()
    assert models == [{"id": "ok"}]


# ─── achat / astream_chat / embeddings ─────────────────────────────────────────


async def test_achat_passes_metadata(client):
    with patch("app.llm.client.acompletion", new=AsyncMock(return_value="resp")) as m:
        result = await client.achat("m1", [{"role": "user", "content": "hi"}], "t1", "u1")
    assert result == "resp"
    assert m.await_args.kwargs["metadata"] == {"tenant_id": "t1", "user_id": "u1"}


async def test_achat_propagates_errors(client):
    with (
        patch("app.llm.client.acompletion", new=AsyncMock(side_effect=RuntimeError("x"))),
        pytest.raises(RuntimeError),
    ):
        await client.achat("m1", [], "t1")


async def test_astream_chat_yields_content_deltas(client):
    stream = _AsyncIter([_chunk("Hel"), _chunk(None), _chunk("lo")])
    with patch("app.llm.client.acompletion", new=AsyncMock(return_value=stream)):
        out = [c async for c in client.astream_chat("m", [], "t1")]
    assert out == ["Hel", "lo"]


async def test_astream_chat_propagates_errors(client):
    with (
        patch("app.llm.client.acompletion", new=AsyncMock(side_effect=RuntimeError("x"))),
        pytest.raises(RuntimeError),
    ):
        [c async for c in client.astream_chat("m", [], "t1")]


async def test_aembed_returns_first_vector(client):
    response = MagicMock()
    response.data = [{"embedding": [0.1, 0.2]}]
    with patch("app.llm.client.aembedding", new=AsyncMock(return_value=response)):
        assert await client.aembed("e", "text", "t1") == [0.1, 0.2]


async def test_aembed_propagates_errors(client):
    with (
        patch("app.llm.client.aembedding", new=AsyncMock(side_effect=RuntimeError("x"))),
        pytest.raises(RuntimeError),
    ):
        await client.aembed("e", "text", "t1")


async def test_aembed_batch_returns_all_vectors(client):
    response = MagicMock()
    response.data = [{"embedding": [1.0]}, {"embedding": [2.0]}]
    with patch("app.llm.client.aembedding", new=AsyncMock(return_value=response)):
        assert await client.aembed_batch("e", ["a", "b"], "t1") == [[1.0], [2.0]]


async def test_aembed_batch_propagates_errors(client):
    with (
        patch("app.llm.client.aembedding", new=AsyncMock(side_effect=RuntimeError("x"))),
        pytest.raises(RuntimeError),
    ):
        await client.aembed_batch("e", ["a"], "t1")
