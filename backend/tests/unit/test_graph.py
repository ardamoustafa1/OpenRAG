from app.rag.graph import GraphService, normalize_entity


def test_normalize_entity_casefold_and_diacritics():
    assert normalize_entity("İstanbul") == normalize_entity("istanbul")
    assert normalize_entity("  Açık  Kaynak ") == "acik kaynak"


def test_normalize_collapses_whitespace():
    assert normalize_entity("New   York") == "new york"


def test_parse_entities_from_clean_json():
    content = '[{"name": "Acme", "type": "org"}, {"name": "GDPR", "type": "law"}]'
    entities = GraphService._parse_entities(content)
    assert entities == [
        {"name": "Acme", "type": "org"},
        {"name": "GDPR", "type": "law"},
    ]


def test_parse_entities_tolerates_code_fence_and_prose():
    content = 'Here are the entities:\n```json\n[{"name": "Acme"}]\n```'
    entities = GraphService._parse_entities(content)
    assert entities == [{"name": "Acme", "type": "concept"}]


def test_parse_entities_accepts_bare_strings():
    content = '["Acme", "GDPR"]'
    entities = GraphService._parse_entities(content)
    assert {"name": "Acme", "type": "concept"} in entities
    assert {"name": "GDPR", "type": "concept"} in entities


def test_parse_entities_invalid_json_returns_empty():
    assert GraphService._parse_entities("not json at all") == []
    assert GraphService._parse_entities("[broken") == []
