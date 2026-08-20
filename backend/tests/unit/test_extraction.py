"""Unit tests for ExtractionService, focused on structured table extraction.

Unstructured itself is stubbed out: running the real `hi_res` partitioner
requires OCR models and is far too slow for a unit test. What we verify here is
our own contract — that `infer_table_structure=True` is requested, that
`metadata.text_as_html` is surfaced as `table_html`, and that the strategy is
chosen correctly per file type.
"""

from unittest.mock import patch

import pytest

from app.rag.extraction import ExtractionService, extraction_service

SAMPLE_TABLE_HTML = (
    "<table><thead><tr><th>Region</th><th>Revenue</th></tr></thead>"
    "<tbody><tr><td>EMEA</td><td>1200</td></tr>"
    "<tr><td>APAC</td><td>900</td></tr></tbody></table>"
)


class _FakeMetadata:
    def __init__(self, text_as_html=None, page_number=1):
        self.text_as_html = text_as_html
        self.page_number = page_number

    def to_dict(self):
        data = {"page_number": self.page_number}
        if self.text_as_html is not None:
            data["text_as_html"] = self.text_as_html
        return data


def _make_element(type_name: str, text: str, text_as_html=None):
    """Build a stand-in for an unstructured Element of the given class name."""
    cls = type(
        type_name,
        (),
        {
            "__str__": lambda self: self._text,
            "__init__": lambda self, text, meta: (
                (
                    setattr(self, "_text", text),
                    setattr(self, "metadata", meta),
                )
                and None
            ),
        },
    )
    return cls(text, _FakeMetadata(text_as_html=text_as_html))


@pytest.fixture
def service():
    return ExtractionService()


def test_partition_requests_table_structure_inference(service):
    """`infer_table_structure=True` must reach unstructured, else tables flatten."""
    with patch("app.rag.extraction.partition") as mock_partition:
        mock_partition.return_value = [
            _make_element("NarrativeText", "Some narrative text about revenue.")
        ]
        service.process_file(b"data", "report.pdf", "application/pdf")

    kwargs = mock_partition.call_args.kwargs
    assert kwargs["infer_table_structure"] is True
    assert kwargs["strategy"] == "hi_res"


def test_table_element_carries_html(service):
    with patch("app.rag.extraction.partition") as mock_partition:
        mock_partition.return_value = [
            _make_element("Title", "Quarterly Results"),
            _make_element(
                "Table",
                "Region Revenue EMEA 1200 APAC 900",
                text_as_html=SAMPLE_TABLE_HTML,
            ),
        ]
        result = service.process_file(b"data", "report.pdf", "application/pdf")

    elements = result["elements"]
    assert len(elements) == 2

    title, table = elements
    # Non-table elements must not gain the field at all
    assert "table_html" not in title

    assert table["type"] == "Table"
    assert table["table_html"] == SAMPLE_TABLE_HTML
    assert "<td>EMEA</td>" in table["table_html"]
    # Flattened text is still preserved for embedding/BM25
    assert "EMEA" in table["text"]


def test_table_without_inferred_html_yields_none(service):
    """A Table the model could not structure gets table_html=None, not a KeyError."""
    with patch("app.rag.extraction.partition") as mock_partition:
        mock_partition.return_value = [
            _make_element("Table", "Region Revenue EMEA 1200", text_as_html=None)
        ]
        result = service.process_file(b"data", "report.pdf", "application/pdf")

    table = result["elements"][0]
    assert "table_html" in table
    assert table["table_html"] is None


def test_blank_html_is_normalised_to_none(service):
    with patch("app.rag.extraction.partition") as mock_partition:
        mock_partition.return_value = [
            _make_element("Table", "Some table text here", text_as_html="   ")
        ]
        result = service.process_file(b"data", "report.pdf", "application/pdf")

    assert result["elements"][0]["table_html"] is None


def test_table_chunk_elements_also_carry_html(service):
    """Unstructured emits TableChunk when splitting very large tables."""
    with patch("app.rag.extraction.partition") as mock_partition:
        mock_partition.return_value = [
            _make_element(
                "TableChunk", "Region Revenue EMEA 1200", text_as_html=SAMPLE_TABLE_HTML
            )
        ]
        result = service.process_file(b"data", "report.pdf", "application/pdf")

    assert result["elements"][0]["table_html"] == SAMPLE_TABLE_HTML


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("sales.xlsx", "fast"),
        ("SALES.XLSX", "fast"),
        ("macro.xlsm", "fast"),
        ("legacy.xls", "fast"),
        ("export.csv", "fast"),
        ("export.tsv", "fast"),
        ("report.pdf", "hi_res"),
        ("scan.png", "hi_res"),
        ("notes.docx", "hi_res"),
        ("", "hi_res"),
    ],
)
def test_strategy_resolution_per_extension(filename, expected):
    """hi_res is PDF/image specific; spreadsheets must not request OCR layout."""
    assert ExtractionService._resolve_strategy(filename) == expected


def test_xlsx_partition_uses_fast_strategy(service):
    with patch("app.rag.extraction.partition") as mock_partition:
        mock_partition.return_value = [
            _make_element("Table", "Q1 100 Q2 200", text_as_html=SAMPLE_TABLE_HTML)
        ]
        result = service.process_file(
            b"data",
            "sales.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    assert mock_partition.call_args.kwargs["strategy"] == "fast"
    assert mock_partition.call_args.kwargs["infer_table_structure"] is True
    assert result["elements"][0]["table_html"] == SAMPLE_TABLE_HTML


def test_extraction_failure_propagates(service):
    with patch("app.rag.extraction.partition", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            service.process_file(b"data", "report.pdf", "application/pdf")


def test_module_level_singleton_is_extraction_service():
    assert isinstance(extraction_service, ExtractionService)


# ─── Chart-vision wiring (Image elements) ──────────────────────────────────


class _FakeImageMetadata:
    def __init__(self, image_base64=None, image_mime_type="image/png", page_number=1):
        self.image_base64 = image_base64
        self.image_mime_type = image_mime_type
        self.page_number = page_number

    def to_dict(self):
        return {"page_number": self.page_number}


def _make_image_element(image_base64="ZmFrZQ=="):  # base64 of "fake"
    cls = type(
        "Image",
        (),
        {
            "__str__": lambda self: "",  # Image elements carry no text of their own
            "__init__": lambda self, meta: setattr(self, "metadata", meta),
        },
    )
    return cls(_FakeImageMetadata(image_base64=image_base64))


def test_partition_requests_image_payload_when_chart_vision_enabled(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch("app.rag.extraction.partition") as mock_partition,
    ):
        mock_partition.return_value = [
            _make_element("NarrativeText", "Some narrative text.")
        ]
        service.process_file(b"data", "report.pdf", "application/pdf")

    kwargs = mock_partition.call_args.kwargs
    assert kwargs["extract_image_block_types"] == ["Image"]
    assert kwargs["extract_image_block_to_payload"] is True


def test_partition_skips_image_payload_when_chart_vision_disabled(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", False),
        patch("app.rag.extraction.partition") as mock_partition,
    ):
        mock_partition.return_value = [
            _make_element("NarrativeText", "Some narrative text.")
        ]
        service.process_file(b"data", "report.pdf", "application/pdf")

    kwargs = mock_partition.call_args.kwargs
    assert "extract_image_block_types" not in kwargs


def test_image_element_becomes_chart_description_when_available(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch(
            "app.rag.extraction.chart_vision_service.describe_chart_sync",
            return_value="Bar chart showing Q1-Q4 revenue growth.",
        ) as mock_describe,
        patch("app.rag.extraction.partition") as mock_partition,
    ):
        mock_partition.return_value = [_make_image_element()]
        result = service.process_file(
            b"data", "report.pdf", "application/pdf", tenant_id="t1"
        )

    mock_describe.assert_called_once()
    call_args = mock_describe.call_args.args
    assert call_args[0] == b"fake"  # decoded image bytes
    assert call_args[1] == "t1"  # tenant_id threaded through

    elements = result["elements"]
    assert len(elements) == 1
    assert elements[0]["type"] == "Image"
    assert "Bar chart showing Q1-Q4 revenue growth." in elements[0]["text"]
    assert elements[0]["chart_description"] == elements[0]["text"]


def test_image_element_dropped_when_not_a_chart(service):
    """describe_chart_sync returns None for non-chart images (logos, photos) —
    those elements must be dropped, not indexed as empty/junk content."""
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", True),
        patch(
            "app.rag.extraction.chart_vision_service.describe_chart_sync",
            return_value=None,
        ),
        patch("app.rag.extraction.partition") as mock_partition,
    ):
        mock_partition.return_value = [
            _make_image_element(),
            _make_element("NarrativeText", "Real content."),
        ]
        result = service.process_file(b"data", "report.pdf", "application/pdf")

    assert len(result["elements"]) == 1
    assert result["elements"][0]["text"] == "Real content."


def test_image_element_skipped_entirely_when_chart_vision_disabled(service):
    with (
        patch("app.rag.chart_vision.settings.RAG_CHART_VISION_ENABLED", False),
        patch("app.rag.extraction.partition") as mock_partition,
    ):
        mock_partition.return_value = [
            _make_image_element(),
            _make_element("NarrativeText", "Real content."),
        ]
        result = service.process_file(b"data", "report.pdf", "application/pdf")

    assert len(result["elements"]) == 1
    assert result["elements"][0]["text"] == "Real content."
