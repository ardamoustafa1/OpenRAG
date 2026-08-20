"""Multimodal / visual retrieval foundation.

Text extraction (OCR) throws away layout, diagrams, charts, stamps, and
handwriting — exactly the signal that matters in engineering drawings,
financial statements, and scanned forms. Visual retrieval (ColPali-style)
embeds the *rendered page image* instead, so the page is retrievable by what
it looks like, not just the text OCR happened to recover.

This module is the pluggable foundation:

  * `VisualEmbedder` — the interface retrieval/ingestion code depends on.
  * `NoOpVisualEmbedder` — default; visual retrieval disabled.
  * `ColPaliVisualEmbedder` — local, open-source ColPali (lazy-imported so the
    heavy torch/colpali-engine dependencies are NOT pulled into the default
    install). Enable with the `multimodal` extra + RAG_MULTIMODAL_ENABLED.

`render_pdf_pages` turns a PDF into page images using PyMuPDF (also an optional
dependency). Everything degrades gracefully: with the extra uninstalled and
the flag off, this module is inert and imposes zero cost.

See docs/MULTIMODAL.md for enabling and wiring a page-image collection.

Ingestion wiring: `app/workers/ingestion_tasks.py`'s `_process_document_async`
calls `render_pdf_pages` + `visual_embedder.embed_pages_multivector` +
`vector_store.upsert_page_vectors` (via `asyncio.to_thread`, since embedding
is CPU/GPU-bound and blocking) whenever `RAG_MULTIMODAL_ENABLED` is on and
the embedder is available — a failure there is logged and skipped rather
than failing the document. `app/api/v1/documents.py`'s `delete_document`
calls `vector_store.delete_pages_by_document` alongside the text-collection
delete, so page vectors don't outlive the document.
"""

import abc
import io
from typing import Any

import structlog

from app.core.config import settings

logger = structlog.get_logger()


def mean_pool(patch_vectors: list[list[float]]) -> list[float]:
    """
    Pool a ColPali multi-vector (one vector per image patch / query token) down
    to a single dense vector by element-wise mean.

    Used when the Qdrant collection is single-vector (no MAX_SIM multivector
    support). Pure Python on purpose: no torch needed, and it keeps the pooling
    behaviour identical between the embedder and the store.
    """
    if not patch_vectors:
        return []
    dim = len(patch_vectors[0])
    totals = [0.0] * dim
    for vec in patch_vectors:
        if len(vec) != dim:
            raise VisualEmbedderError(
                "Ragged multi-vector: all patch vectors must share a dimension "
                f"(expected {dim}, got {len(vec)})"
            )
        for i, value in enumerate(vec):
            totals[i] += float(value)
    count = float(len(patch_vectors))
    return [t / count for t in totals]


class VisualEmbedderError(RuntimeError):
    """Raised when visual embedding is requested but its dependencies are absent."""


class VisualEmbedder(abc.ABC):
    @property
    @abc.abstractmethod
    def is_available(self) -> bool:
        """Whether this embedder can actually produce vectors."""

    @abc.abstractmethod
    def embed_pages(self, page_images: list[bytes]) -> list[list[float]]:
        """Embed rendered page images into vectors for indexing/search."""

    def embed_pages_multivector(
        self, page_images: list[bytes]
    ) -> list[list[list[float]]]:
        """
        Per-page multi-vector (one vector per image patch), for Qdrant
        collections configured with MAX_SIM multivector comparison. Default
        implementation wraps `embed_pages` so single-vector embedders still
        satisfy the interface.
        """
        return [[vec] for vec in self.embed_pages(page_images)]

    def embed_query(self, query: str) -> list[list[float]]:
        """
        Embed a text query with the visual model's *text tower* so it lands in
        the same space as the page embeddings. Returns a multi-vector (one
        vector per query token); `mean_pool` collapses it when the target
        collection is single-vector.
        """
        return []


class NoOpVisualEmbedder(VisualEmbedder):
    """Default when multimodal retrieval is disabled — produces nothing."""

    @property
    def is_available(self) -> bool:
        return False

    def embed_pages(self, page_images: list[bytes]) -> list[list[float]]:
        return []

    def embed_pages_multivector(
        self, page_images: list[bytes]
    ) -> list[list[list[float]]]:
        return []

    def embed_query(self, query: str) -> list[list[float]]:
        return []


class ColPaliVisualEmbedder(VisualEmbedder):
    """
    Local ColPali page embedder. Loads lazily on first use so importing this
    module never drags in torch. Requires the `multimodal` extra:

        pip install ".[multimodal]"
    """

    def __init__(self, model_name: str = "vidore/colpali-v1.3") -> None:
        self.model_name = model_name
        self._model: Any = None
        self._processor: Any = None
        self._load_failed = False

    def _ensure_loaded(self) -> None:
        if self._model is not None or self._load_failed:
            return
        try:
            import torch  # noqa: F401
            from colpali_engine.models import ColPali, ColPaliProcessor

            self._model = ColPali.from_pretrained(self.model_name)
            self._processor = ColPaliProcessor.from_pretrained(self.model_name)
            logger.info("Loaded ColPali visual model", model=self.model_name)
        except ImportError as e:
            self._load_failed = True
            raise VisualEmbedderError(
                "RAG_MULTIMODAL_ENABLED is on but the visual model dependencies "
                "are not installed. Install them with: pip install '.[multimodal]'"
            ) from e
        except Exception as e:
            self._load_failed = True
            raise VisualEmbedderError(f"Failed to load ColPali model: {e}") from e

    @property
    def is_available(self) -> bool:
        try:
            self._ensure_loaded()
            return self._model is not None
        except VisualEmbedderError:
            return False

    # ─── Tensor plumbing ──────────────────────────────────────────────────

    @staticmethod
    def _decode_images(page_images: list[bytes]) -> list[Any]:
        """Decode PNG/JPEG page bytes into RGB PIL images."""
        try:
            from PIL import Image
        except ImportError as e:  # pragma: no cover - covered via monkeypatch
            raise VisualEmbedderError(
                "Pillow is required to decode page images. Install the extra "
                "with: pip install '.[multimodal]'"
            ) from e

        images = []
        for idx, raw in enumerate(page_images):
            if not raw:
                raise VisualEmbedderError(f"Page image #{idx} is empty")
            try:
                images.append(Image.open(io.BytesIO(raw)).convert("RGB"))
            except Exception as e:
                raise VisualEmbedderError(
                    f"Page image #{idx} could not be decoded: {e}"
                ) from e
        return images

    def _to_device(self, batch: Any) -> Any:
        """Move a processor batch onto the model's device, tolerating both
        BatchFeature (`.to(device)`) and plain-dict processor outputs."""
        device = getattr(self._model, "device", None)
        if device is None:
            return batch
        mover = getattr(batch, "to", None)
        if callable(mover):
            return mover(device)
        return {
            k: (v.to(device) if hasattr(v, "to") else v)  # type: ignore[union-attr]
            for k, v in batch.items()
        }

    def _forward(self, batch: Any) -> list[list[list[float]]]:
        """
        Run the model and convert its (batch, patches, dim) output into plain
        nested Python floats — one list of patch vectors per input item.
        """
        import torch

        batch = self._to_device(batch)
        with torch.no_grad():
            outputs = self._model(**batch)

        # ColPali returns the multi-vector tensor directly; some wrappers box
        # it in an object with `.embeddings`.
        tensor = getattr(outputs, "embeddings", outputs)
        result: list[list[list[float]]] = []
        for item in tensor:
            result.append(item.to(torch.float32).cpu().tolist())
        return result

    # ─── Public API ───────────────────────────────────────────────────────

    def embed_pages_multivector(
        self, page_images: list[bytes]
    ) -> list[list[list[float]]]:
        """
        Full ColPali page embedding: one vector *per image patch* per page.
        This is the representation ColPali is trained for — late-interaction
        MAX_SIM scoring against the per-token query vectors.
        """
        if not page_images:
            return []
        self._ensure_loaded()
        images = self._decode_images(page_images)
        batch = self._processor.process_images(images)
        embeddings = self._forward(batch)
        logger.info(
            "Embedded document pages with ColPali",
            pages=len(embeddings),
            model=self.model_name,
        )
        return embeddings

    def embed_pages(self, page_images: list[bytes]) -> list[list[float]]:
        """
        Mean-pooled single vector per page — for Qdrant collections without
        MAX_SIM multivector support. Prefer `embed_pages_multivector` when the
        collection supports it (see `VectorStoreService.upsert_page_vectors`).
        """
        return [mean_pool(page) for page in self.embed_pages_multivector(page_images)]

    def embed_query(self, query: str) -> list[list[float]]:
        """Embed a text query with ColPali's text tower (per-token vectors)."""
        if not query or not query.strip():
            return []
        self._ensure_loaded()
        batch = self._processor.process_queries([query])
        embeddings = self._forward(batch)
        return embeddings[0] if embeddings else []


def get_visual_embedder() -> VisualEmbedder:
    """Return the configured embedder — NoOp unless multimodal is enabled."""
    if not settings.RAG_MULTIMODAL_ENABLED:
        return NoOpVisualEmbedder()
    return ColPaliVisualEmbedder()


def render_pdf_pages(file_bytes: bytes, dpi: int = 150) -> list[bytes]:
    """
    Render each PDF page to a PNG image (PyMuPDF). Returns [] if PyMuPDF isn't
    installed or the bytes aren't a PDF — visual indexing is best-effort.
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        logger.warning(
            "RAG_MULTIMODAL_ENABLED but PyMuPDF is not installed — "
            "skipping page rendering (pip install '.[multimodal]')"
        )
        return []

    try:
        images: list[bytes] = []
        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            for page in doc:
                pixmap = page.get_pixmap(matrix=matrix)
                images.append(pixmap.tobytes("png"))
        return images
    except Exception as e:
        logger.warning("PDF page rendering failed", error=str(e))
        return []


visual_embedder = get_visual_embedder()
