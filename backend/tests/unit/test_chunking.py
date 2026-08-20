from app.rag.chunking import ChunkingService

SAMPLE_TABLE_HTML = (
    "<table><thead><tr><th>Region</th><th>Revenue</th></tr></thead>"
    "<tbody><tr><td>EMEA</td><td>1200</td></tr>"
    "<tr><td>APAC</td><td>900</td></tr></tbody></table>"
)


def test_chunk_elements_structural():
    # Use a small max_tokens to test limits without huge texts
    service = ChunkingService(max_tokens=100)

    elements = [
        {"type": "Title", "text": "Introduction"},
        {"type": "NarrativeText", "text": "This is a short paragraph."},
        {"type": "Title", "text": "Details"},
        {"type": "NarrativeText", "text": "Here are the details."},
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    assert len(chunks) == 2
    assert chunks[0]["section_title"] == "Introduction"
    assert "This is a short paragraph." in chunks[0]["text"]
    assert chunks[1]["section_title"] == "Details"
    assert "Here are the details." in chunks[1]["text"]


def test_recursive_split():
    service = ChunkingService(max_tokens=10, overlap=0)
    text = "Paragraph one is short.\n\nParagraph two is also short.\n\nParagraph three."

    chunks = service._recursive_split(text, "Test Section", "doc1")

    assert len(chunks) > 1
    assert chunks[0]["section_title"] == "Test Section"
    assert "Paragraph one" in chunks[0]["text"]


def test_recursive_split_applies_overlap():
    service = ChunkingService(max_tokens=20, overlap=10)
    text = (
        "First sentence about apples in the garden.\n\n"
        "Second sentence about oranges from the market.\n\n"
        "Third sentence about bananas in the kitchen.\n\n"
        "Fourth sentence about grapes on the vine.\n\n"
        "Fifth sentence about lemons near the fence."
    )

    chunks = service._recursive_split(text, "Fruits", "doc1")

    assert len(chunks) > 1
    # The tail of chunk N must reappear at the start of chunk N+1
    found_overlap = False
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        prev_sentences = [s for s in prev["text"].replace("\n\n", " ").split(". ") if s]
        if prev_sentences and prev_sentences[-1].strip(". ") in nxt["text"]:
            found_overlap = True
    assert found_overlap


def test_recursive_split_splits_oversized_paragraph_by_sentence():
    service = ChunkingService(max_tokens=15, overlap=0)
    # One giant paragraph with no \n\n breaks — must fall back to sentences
    text = (
        "Alpha sentence one is here. Beta sentence two is here. "
        "Gamma sentence three is here. Delta sentence four is here. "
        "Epsilon sentence five is here."
    )

    chunks = service._recursive_split(text, "Section", "doc1")

    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk["token_count"] <= 15


def test_chunk_elements_carries_overlap_between_chunks():
    service = ChunkingService(max_tokens=30, overlap=15)
    elements = [
        {
            "type": "NarrativeText",
            "text": "The quarterly revenue grew by ten percent this year.",
        },
        {
            "type": "NarrativeText",
            "text": "Operating costs were reduced by five percent overall.",
        },
        {
            "type": "NarrativeText",
            "text": "Profit margins improved significantly across all regions.",
        },
        {
            "type": "NarrativeText",
            "text": "The board of directors approved the new annual budget.",
        },
        {
            "type": "NarrativeText",
            "text": "Hiring plans for the next fiscal year were also expanded.",
        },
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    assert len(chunks) >= 2
    # Some sentence content from an earlier chunk should reappear in a later one
    combined_later = " ".join(c["text"] for c in chunks[1:])
    overlap_present = any(
        sentence.strip() and sentence.strip() in combined_later
        for sentence in chunks[0]["text"].split(".")
        if len(sentence.strip()) > 10
    )
    assert overlap_present


def test_table_chunk_carries_table_html():
    service = ChunkingService(max_tokens=100)
    elements = [
        {"type": "Title", "text": "Quarterly Results"},
        {
            "type": "Table",
            "text": "Region Revenue EMEA 1200 APAC 900",
            "table_html": SAMPLE_TABLE_HTML,
        },
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    table_chunks = [c for c in chunks if "table_html" in c]
    assert len(table_chunks) == 1
    assert table_chunks[0]["table_html"] == SAMPLE_TABLE_HTML
    assert table_chunks[0]["section_title"] == "Quarterly Results"
    assert "EMEA" in table_chunks[0]["text"]


def test_table_chunk_without_html_is_backwards_compatible():
    """Elements produced before this feature have no table_html key at all."""
    service = ChunkingService(max_tokens=100)
    elements = [
        {"type": "Table", "text": "Region Revenue EMEA 1200"},
        {"type": "Table", "text": "Region Revenue APAC 900", "table_html": None},
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    assert len(chunks) == 2
    for chunk in chunks:
        assert "table_html" not in chunk


def test_non_table_chunks_never_get_table_html():
    service = ChunkingService(max_tokens=100)
    elements = [
        {"type": "Title", "text": "Intro"},
        {"type": "NarrativeText", "text": "A plain paragraph of prose."},
        {"type": "ListItem", "text": "A bullet point."},
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    assert chunks
    for chunk in chunks:
        assert "table_html" not in chunk


def test_oversized_table_split_keeps_html_on_every_fragment():
    service = ChunkingService(max_tokens=10, overlap=0)
    big_table_text = "\n\n".join(
        f"Row {i} region alpha revenue {i * 100} units sold {i * 7}" for i in range(12)
    )
    elements = [
        {"type": "Table", "text": big_table_text, "table_html": SAMPLE_TABLE_HTML}
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk["table_html"] == SAMPLE_TABLE_HTML


def test_table_chunk_element_type_is_handled():
    """Unstructured emits TableChunk for very large tables."""
    service = ChunkingService(max_tokens=100)
    elements = [
        {
            "type": "TableChunk",
            "text": "Region Revenue EMEA 1200",
            "table_html": SAMPLE_TABLE_HTML,
        }
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    assert len(chunks) == 1
    assert chunks[0]["table_html"] == SAMPLE_TABLE_HTML


def test_table_flushes_pending_narrative_without_html_leak():
    service = ChunkingService(max_tokens=100)
    elements = [
        {"type": "NarrativeText", "text": "Preceding narrative paragraph."},
        {
            "type": "Table",
            "text": "Region Revenue EMEA 1200",
            "table_html": SAMPLE_TABLE_HTML,
        },
        {"type": "NarrativeText", "text": "Following narrative paragraph."},
    ]

    chunks = service.chunk_elements(elements, document_id="doc1")

    assert len(chunks) == 3
    assert "table_html" not in chunks[0]
    assert chunks[1]["table_html"] == SAMPLE_TABLE_HTML
    assert "table_html" not in chunks[2]
