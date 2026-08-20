import base64
import io
from typing import Any

import langdetect
import structlog
from unstructured.cleaners.core import (
    clean,
    replace_unicode_quotes,
)
from unstructured.partition.auto import partition

from app.rag.chart_vision import chart_vision_service

logger = structlog.get_logger()

# Element types that carry tabular structure. Unstructured emits `TableChunk`
# when a very large table is split during partitioning.
TABLE_ELEMENT_TYPES = frozenset({"Table", "TableChunk"})

# Spreadsheet/delimited formats are parsed by dedicated (non-OCR) partitioners.
# The "hi_res" strategy is PDF/image specific and is either ignored or rejected
# by those partitioners depending on the Unstructured version, so we fall back
# to "fast" for them.
SPREADSHEET_EXTENSIONS = (".xlsx", ".xlsm", ".xls", ".csv", ".tsv")


class ExtractionService:
    """
    Handles extracting text and structural metadata from various file formats
    using Unstructured.io.
    """

    @staticmethod
    def _resolve_strategy(filename: str) -> str:
        """
        Pick the partitioning strategy for a file.

        "hi_res" gives us layout-aware table detection for PDFs and images, but
        it is meaningless (and potentially fatal) for spreadsheet-like formats
        which are read cell-by-cell instead.
        """
        if filename and filename.lower().endswith(SPREADSHEET_EXTENSIONS):
            return "fast"
        return "hi_res"

    @staticmethod
    def _extract_table_html(element: Any) -> str | None:
        """
        Return the HTML representation of a Table element, if Unstructured
        inferred one (`infer_table_structure=True`). Returns None otherwise.
        """
        metadata = getattr(element, "metadata", None)
        if metadata is None:
            return None
        html = getattr(metadata, "text_as_html", None)
        if isinstance(html, str) and html.strip():
            return html
        return None

    def process_file(
        self, file_bytes: bytes, filename: str, content_type: str, tenant_id: str = ""
    ) -> dict[str, Any]:
        """
        Partition the document into structured elements (Title, NarrativeText, Table, etc.).

        `tenant_id` is only used to attribute chart-vision LLM calls (billing/
        tracing metadata) when RAG_CHART_VISION_ENABLED — extraction otherwise
        doesn't need a tenant context. Empty string is fine when the feature
        is off or the caller has no tenant to hand (e.g. a script/test).
        """
        logger.info("Starting extraction", filename=filename, content_type=content_type)

        try:
            # We use `partition` which auto-detects the format.
            # Unstructured uses Tesseract if OCR is needed (e.g. scanned PDF).
            # We pass a file-like object
            strategy = self._resolve_strategy(filename)
            partition_kwargs: dict[str, Any] = {
                "file": io.BytesIO(file_bytes),
                "metadata_filename": filename,
                "content_type": content_type,
                "strategy": strategy,  # hi_res for OCR/layout, fast for spreadsheets
                # Reconstruct real row/column structure for Table elements
                # instead of flattening them into a single line of text.
                "infer_table_structure": True,
            }
            if strategy == "hi_res" and chart_vision_service.enabled:
                # Only worth extracting embedded image bytes when something
                # will actually look at them — this is not free (bigger
                # elements, more memory) and "fast"-strategy formats don't
                # support it at all.
                partition_kwargs["extract_image_block_types"] = ["Image"]
                partition_kwargs["extract_image_block_to_payload"] = True

            elements = partition(**partition_kwargs)

            cleaned_elements: list[dict[str, Any]] = []
            full_text_for_lang: list[str] = []
            table_count = 0
            chart_count = 0

            for element in elements:
                el_type = type(element).__name__
                text = str(element)

                if el_type == "Image" and not text.strip():
                    # A picture has no text of its own — describe it via the
                    # chart-vision model instead of dropping it outright.
                    # Cheap when the feature is off: describe_chart_sync
                    # short-circuits on `not self.enabled` before doing any
                    # work.
                    description = self._describe_image(element, tenant_id)
                    if not description:
                        continue
                    text = description
                else:
                    if not text.strip():
                        continue
                    # Apply cleaners (not meaningful for a chart description,
                    # which is already clean prose from the vision model).
                    text = replace_unicode_quotes(text)
                    text = clean(
                        text,
                        extra_whitespace=True,
                        dashes=True,
                        bullets=True,
                        trailing_punctuation=False,
                    )

                # Only keep element if text remains after cleaning
                if text.strip():
                    # Keep Unstructured metadata like page numbers, element type
                    metadata = (
                        element.metadata.to_dict()
                        if hasattr(element, "metadata")
                        else {}
                    )

                    entry: dict[str, Any] = {
                        "type": el_type,
                        "text": text,
                        "metadata": metadata,
                    }

                    # Preserve the structured HTML rendering of tables so that
                    # downstream chunking/generation can reason over rows and
                    # columns instead of the flattened text.
                    if el_type in TABLE_ELEMENT_TYPES:
                        entry["table_html"] = self._extract_table_html(element)
                        if entry["table_html"]:
                            table_count += 1

                    if el_type == "Image":
                        entry["chart_description"] = text
                        chart_count += 1

                    cleaned_elements.append(entry)

                    if len(full_text_for_lang) < 5000:
                        full_text_for_lang.append(text)

            # Detect language from first few chunks
            lang = "unknown"
            if full_text_for_lang:
                try:
                    lang = langdetect.detect(" ".join(full_text_for_lang[:10]))
                except Exception:
                    pass

            logger.info(
                "Extraction completed",
                filename=filename,
                elements_count=len(cleaned_elements),
                structured_tables=table_count,
                described_charts=chart_count,
                strategy=strategy,
                lang=lang,
            )

            return {"elements": cleaned_elements, "language": lang}

        except Exception as e:
            logger.error("Extraction failed", filename=filename, error=str(e))
            raise

    @staticmethod
    def _describe_image(element: Any, tenant_id: str) -> str | None:
        """Chart-vision description for an Image element, or None (disabled,
        no image bytes available, model call failed, or not a chart)."""
        if not chart_vision_service.enabled:
            return None
        metadata = getattr(element, "metadata", None)
        image_b64 = getattr(metadata, "image_base64", None) if metadata else None
        if not image_b64:
            return None
        try:
            image_bytes = base64.b64decode(image_b64)
        except Exception:
            return None
        mime_type = (
            getattr(metadata, "image_mime_type", None) or "image/png"
        )
        description = chart_vision_service.describe_chart_sync(
            image_bytes, tenant_id, mime_type
        )
        if description:
            return f"[Chart: {description}]"
        return None


extraction_service = ExtractionService()
