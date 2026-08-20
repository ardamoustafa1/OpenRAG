from app.rag.sparse_encoder import encode_document, encode_query


def test_encode_document_stable_indices():
    """Same text must always produce identical indices (stable hashing)."""
    a = encode_document("The quarterly revenue grew significantly.")
    b = encode_document("The quarterly revenue grew significantly.")
    assert a == b
    assert a[0] == sorted(a[0])


def test_encode_document_tf_saturation():
    """Repeating a term increases its weight sublinearly (BM25 saturation)."""
    once_idx, once_val = encode_document("database")
    thrice_idx, thrice_val = encode_document("database database database")

    assert once_idx == thrice_idx
    assert thrice_val[0] > once_val[0]
    # Saturation: 3 occurrences give far less than 3x the weight
    assert thrice_val[0] < 3 * once_val[0]


def test_encode_document_empty():
    assert encode_document("") == ([], [])
    assert encode_document("!!! ...") == ([], [])


def test_encode_query_unit_weights():
    indices, values = encode_query("database indexing performance")
    assert len(indices) == 3
    assert values == [1.0, 1.0, 1.0]
    assert indices == sorted(indices)


def test_encode_query_matches_document_indices():
    """Query terms must hash to the same indices as document terms."""
    doc_idx, _ = encode_document("kubernetes deployment")
    query_idx, _ = encode_query("kubernetes deployment")
    assert set(query_idx) == set(doc_idx)


def test_encode_turkish_diacritics_match():
    """Accented query must hit unaccented document terms and vice versa."""
    doc_idx, _ = encode_document("günlük rapor hazırlandı")
    query_idx, _ = encode_query("gunluk rapor hazirlandi")
    assert set(query_idx) == set(doc_idx)
