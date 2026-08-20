"""Chart/figure image understanding at ingestion time.

`infer_table_structure=True` recovers rows and columns for *tables*, but a bar,
line, or pie chart embedded in a PDF is just a picture: none of its series,
axis labels, or trends ever reach the index. This module closes that gap by
sending the extracted image bytes to a **vision-capable** chat model (through
the LiteLLM proxy, OpenAI-compatible multimodal message format) and storing the
model's prose description alongside the element.

Honest scope: this produces a *description* of what the model can see — chart
type, axis labels, legend entries, the overall trend, and whatever data points
are legible. It is **not** a chart-to-data extractor: numeric series are not
recovered reliably and must not be treated as ground truth.

Failure is always non-fatal. If the model is missing, does not support vision,
times out, or returns junk, `describe_chart` returns ``None`` and ingestion
proceeds exactly as before — mirroring the error handling in
`app.rag.contextual.ContextualEnricher._situate`.
"""

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import structlog

from app.core.config import settings
from app.llm.client import llm_client

logger = structlog.get_logger()

# Mime types we are willing to hand to a vision model. Anything else (SVG,
# TIFF, …) is skipped rather than guessed at.
SUPPORTED_IMAGE_MIME_TYPES = frozenset(
    {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}
)

DEFAULT_IMAGE_MIME_TYPE = "image/png"

_PROMPT = (
    "You are looking at an image extracted from a document. "
    "If it is a chart, graph, or diagram, describe it for a search index:\n"
    "1. The chart type (bar, line, pie, scatter, flow diagram, ...).\n"
    "2. The title, axis labels, units, and legend/series names you can read.\n"
    "3. The overall trend or comparison it shows, plus any data points or "
    "values that are clearly legible.\n"
    "Only state what you can actually see — never invent numbers. "
    "If the image is not a chart or diagram (e.g. a logo, photo, or decorative "
    "element), reply with exactly: NOT_A_CHART\n"
    "Answer in the same language as the labels in the image. "
    "Output only the description, no preamble."
)

# Sentinel the prompt asks for when the image carries no analysable content.
_NOT_A_CHART = "NOT_A_CHART"


class ChartVisionService:
    """Describes chart/figure images via a vision-capable chat model."""

    def __init__(self) -> None:
        # Read lazily off `settings` on each access so tests (and runtime
        # config reloads) can flip the flag without re-instantiating.
        self._executor: ThreadPoolExecutor | None = None

    @property
    def model(self) -> str:
        return settings.RAG_CHART_VISION_MODEL

    @property
    def enabled(self) -> bool:
        return bool(settings.RAG_CHART_VISION_ENABLED)

    @staticmethod
    def _build_data_url(image_bytes: bytes, mime_type: str) -> str:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        return f"data:{mime_type};base64,{encoded}"

    def _build_messages(
        self, image_bytes: bytes, mime_type: str
    ) -> list[dict[str, Any]]:
        """OpenAI-compatible multimodal user message (LiteLLM passes it through)."""
        return [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": self._build_data_url(image_bytes, mime_type)
                        },
                    },
                ],
            }
        ]

    async def describe_chart(
        self,
        image_bytes: bytes,
        tenant_id: str,
        mime_type: str = DEFAULT_IMAGE_MIME_TYPE,
    ) -> str | None:
        """
        Return a prose description of the chart in `image_bytes`, or ``None``.

        ``None`` is returned — never an exception — when the feature is
        disabled, the image is unusable, the model call fails, or the model
        says the image is not a chart. Ingestion must never break because a
        picture could not be described.
        """
        if not self.enabled:
            return None
        if not image_bytes:
            return None

        max_bytes = settings.RAG_CHART_VISION_MAX_IMAGE_BYTES
        if max_bytes and len(image_bytes) > max_bytes:
            logger.info(
                "Skipping chart image above size budget",
                size_bytes=len(image_bytes),
                max_bytes=max_bytes,
            )
            return None

        normalised_mime = (mime_type or DEFAULT_IMAGE_MIME_TYPE).lower().strip()
        if normalised_mime not in SUPPORTED_IMAGE_MIME_TYPES:
            logger.info("Skipping chart image with unsupported mime type",
                        mime_type=normalised_mime)
            return None

        try:
            response = await asyncio.wait_for(
                llm_client.achat(
                    model=self.model,
                    messages=self._build_messages(image_bytes, normalised_mime),
                    tenant_id=tenant_id,
                    temperature=0.0,
                    max_tokens=settings.RAG_CHART_VISION_MAX_TOKENS,
                ),
                timeout=settings.RAG_CHART_VISION_TIMEOUT_SECONDS,
            )
            content = response.choices[0].message.content or ""
        except Exception as e:
            # Model missing, no vision support, timeout, proxy down — all the
            # same to us: skip the description, keep the document.
            logger.warning(
                "Chart description failed — indexing element without it",
                model=self.model,
                error=str(e),
            )
            return None

        description = content.strip()
        if not description:
            return None
        if _NOT_A_CHART in description.upper():
            return None
        return description

    def describe_chart_sync(
        self,
        image_bytes: bytes,
        tenant_id: str,
        mime_type: str = DEFAULT_IMAGE_MIME_TYPE,
    ) -> str | None:
        """
        Blocking wrapper for callers that are not coroutines (extraction runs
        synchronously inside Unstructured's partitioning pipeline).

        The coroutine is executed on a dedicated worker thread with its own
        event loop, so this is safe both from plain sync code and from code
        already running inside an event loop (where `asyncio.run` would raise).
        """
        if not self.enabled:
            return None

        def _run() -> str | None:
            return asyncio.run(self.describe_chart(image_bytes, tenant_id, mime_type))

        try:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="chart-vision"
                )
            future = self._executor.submit(_run)
            return future.result(
                timeout=settings.RAG_CHART_VISION_TIMEOUT_SECONDS + 5
            )
        except Exception as e:
            logger.warning(
                "Chart description bridge failed — indexing element without it",
                error=str(e),
            )
            return None


chart_vision_service = ChartVisionService()
