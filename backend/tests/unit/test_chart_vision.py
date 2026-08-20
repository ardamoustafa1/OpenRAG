from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.rag.chart_vision import ChartVisionService, chart_vision_service

pytestmark = pytest.mark.asyncio


def _llm_response(text: str) -> MagicMock:
    resp = MagicMock()
    resp.choices = [MagicMock(message=MagicMock(content=text))]
    return resp


@pytest.fixture
def service():
    return ChartVisionService()


async def test_disabled_returns_none_without_calling_llm(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", False),
        patch("app.rag.chart_vision.llm_client.achat", new=AsyncMock()) as fake_achat,
    ):
        result = await service.describe_chart(b"fake-bytes", "t1")

    assert result is None
    fake_achat.assert_not_awaited()


async def test_empty_image_bytes_returns_none(service):
    with patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True):
        result = await service.describe_chart(b"", "t1")
    assert result is None


async def test_oversized_image_is_skipped(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_MAX_IMAGE_BYTES", 10),
    ):
        result = await service.describe_chart(b"x" * 100, "t1")
    assert result is None


async def test_unsupported_mime_type_is_skipped(service):
    with patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True):
        result = await service.describe_chart(b"fake", "t1", mime_type="image/svg+xml")
    assert result is None


async def test_successful_description_is_returned(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch(
            "app.rag.chart_vision.llm_client.achat",
            new=AsyncMock(
                return_value=_llm_response("Bar chart of quarterly revenue by region.")
            ),
        ),
    ):
        result = await service.describe_chart(b"fake-bytes", "t1")

    assert result == "Bar chart of quarterly revenue by region."


async def test_not_a_chart_sentinel_returns_none(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch(
            "app.rag.chart_vision.llm_client.achat",
            new=AsyncMock(return_value=_llm_response("NOT_A_CHART")),
        ),
    ):
        result = await service.describe_chart(b"fake-bytes", "t1")

    assert result is None


async def test_model_failure_returns_none_not_exception(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch(
            "app.rag.chart_vision.llm_client.achat",
            new=AsyncMock(side_effect=RuntimeError("proxy down")),
        ),
    ):
        result = await service.describe_chart(b"fake-bytes", "t1")

    assert result is None


async def test_timeout_returns_none(service):
    async def _slow(*args, **kwargs):
        import asyncio

        await asyncio.sleep(10)

    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_TIMEOUT_SECONDS", 0.05),
        patch("app.rag.chart_vision.llm_client.achat", new=_slow),
    ):
        result = await service.describe_chart(b"fake-bytes", "t1")

    assert result is None


def test_sync_bridge_disabled_returns_none_immediately(service):
    with patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", False):
        result = service.describe_chart_sync(b"fake-bytes", "t1")
    assert result is None


def test_sync_bridge_runs_async_path_on_worker_thread(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_TIMEOUT_SECONDS", 5.0),
        patch(
            "app.rag.chart_vision.llm_client.achat",
            new=AsyncMock(return_value=_llm_response("Pie chart of market share.")),
        ),
    ):
        result = service.describe_chart_sync(b"fake-bytes", "t1")

    assert result == "Pie chart of market share."


def test_module_level_singleton_is_chart_vision_service():
    assert isinstance(chart_vision_service, ChartVisionService)
