from app.rag.context_builder import ContextBuilder


def _chunk(chunk_id: str, text: str, doc_name: str = "doc.pdf") -> dict:
    return {
        "id": chunk_id,
        "payload": {
            "text": text,
            "document_name": doc_name,
            "section_title": "Intro",
        },
    }


def test_build_context_includes_table_html_when_present():
    builder = ContextBuilder()
    chunk = {
        "id": "1",
        "payload": {
            "text": "Revenue Q1 Q2",
            "document_name": "report.xlsx",
            "section_title": "Sheet1",
            "table_html": "<table><tr><td>Revenue</td><td>Q1</td><td>Q2</td></tr></table>",
        },
    }

    _, context_str = builder.build_context([chunk], max_context_tokens=1000)

    assert "<table>" in context_str
    assert "Revenue Q1 Q2" in context_str


def test_build_context_omits_table_html_key_for_plain_text_chunks():
    builder = ContextBuilder()
    chunk = _chunk("1", "Just narrative text, no table.")

    _, context_str = builder.build_context([chunk], max_context_tokens=1000)

    assert "<table>" not in context_str


def test_deduplicate_removes_exact_duplicates():
    builder = ContextBuilder()
    chunks = [
        _chunk("1", "The quarterly revenue grew by ten percent this year."),
        _chunk("2", "The quarterly revenue grew by ten percent this year."),
    ]
    assert len(builder._deduplicate(chunks)) == 1


def test_deduplicate_removes_near_duplicates():
    builder = ContextBuilder(sim_threshold=0.5)
    chunks = [
        _chunk("1", "The quarterly revenue grew by ten percent this fiscal year."),
        _chunk(
            "2", "The quarterly revenue grew by ten percent this fiscal year again."
        ),
        _chunk("3", "Employee onboarding requires a signed security policy document."),
    ]
    deduped = builder._deduplicate(chunks)
    ids = [c["id"] for c in deduped]
    assert "1" in ids  # better-ranked duplicate survives
    assert "2" not in ids
    assert "3" in ids  # unrelated chunk survives


def test_deduplicate_keeps_distinct_texts():
    builder = ContextBuilder()
    chunks = [
        _chunk("1", "Alpha beta gamma delta epsilon zeta."),
        _chunk("2", "Completely different content about databases and indexing."),
    ]
    assert len(builder._deduplicate(chunks)) == 2


def test_build_context_respects_token_budget():
    builder = ContextBuilder()
    chunks = [
        _chunk(str(i), f"Unique sentence number {i} about topic {i}.")
        for i in range(50)
    ]

    used, context = builder.build_context(chunks, max_context_tokens=100)

    assert len(used) < 50
    assert context
    # Formatting must include source header
    assert "[Kaynak:" in context
