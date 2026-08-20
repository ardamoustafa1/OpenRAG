from app.rag.citation import citation_service


def _chunks():
    return [
        {
            "id": "c1",
            "document_name": "Policy.pdf",
            "section_title": "Remote Work",
            "original_text": (
                "Employees may work remotely up to three days per week. "
                "Remote work requests must be approved by the direct manager."
            ),
        },
        {
            "id": "c2",
            "document_name": "Handbook.pdf",
            "section_title": "Leave",
            "original_text": "Annual leave is twenty days for all full-time employees.",
        },
    ]


def test_parse_inline_markers_turkish_and_english():
    text = (
        "Uzaktan çalışma üç gündür [Kaynak: Policy.pdf, Bölüm: Remote Work]. "
        "Leave is twenty days [Source: Handbook.pdf]."
    )
    markers = citation_service.parse_inline_markers(text)
    assert {"document_name": "Policy.pdf", "section": "Remote Work"} in markers
    assert {"document_name": "Handbook.pdf", "section": None} in markers


def test_grounded_sentence_matches_source():
    response = "Employees may work remotely up to three days per week."
    result = citation_service.match_sentences_to_sources(response, _chunks())

    assert result["groundedness"] == 1.0
    assert result["citations"][0]["grounded"] is True
    assert result["citations"][0]["chunk_id"] == "c1"
    assert result["citations"][0]["document_name"] == "Policy.pdf"


def test_hallucinated_sentence_lowers_groundedness():
    response = (
        "Employees may work remotely up to three days per week. "
        "The company also provides free helicopter commuting on Fridays."
    )
    result = citation_service.match_sentences_to_sources(response, _chunks())

    assert result["groundedness"] < 1.0
    hallucinated = [c for c in result["citations"] if not c["grounded"]]
    assert len(hallucinated) == 1
    assert "helicopter" in hallucinated[0]["sentence"]


def test_inline_marker_counts_as_grounded():
    # Sentence with low lexical overlap but a valid explicit marker
    response = "Bu konu şirket kurallarında düzenlenmiştir [Kaynak: Policy.pdf]."
    result = citation_service.match_sentences_to_sources(response, _chunks())

    assert result["citations"][0]["grounded"] is True


def test_marker_naming_unknown_doc_not_grounded():
    response = "Bu tamamen farklı bağımsız bilgidir [Kaynak: Nonexistent.pdf]."
    result = citation_service.match_sentences_to_sources(response, _chunks())

    assert result["citations"][0]["grounded"] is False


def test_short_filler_sentences_skipped():
    response = "Elbette! Employees may work remotely up to three days per week."
    result = citation_service.match_sentences_to_sources(response, _chunks())

    # "Elbette!" must not count against groundedness
    assert result["groundedness"] == 1.0


def test_empty_response_is_vacuously_grounded():
    result = citation_service.match_sentences_to_sources("", _chunks())
    assert result["groundedness"] == 1.0
    assert result["citations"] == []
