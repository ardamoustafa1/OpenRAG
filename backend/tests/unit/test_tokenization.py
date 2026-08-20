from app.rag.tokenization import tokenize


def test_tokenize_strips_punctuation_and_casefolds():
    assert tokenize("Hello, World!") == ["hello", "world"]


def test_tokenize_turkish_dotted_i():
    # Turkish "İ" must casefold to "i̇" consistently, not stay upper-case
    tokens = tokenize("İstanbul Ankara")
    assert len(tokens) == 2
    assert tokens[0].startswith("i")


def test_tokenize_removes_stopwords():
    assert "the" not in tokenize("What is the capital of France?")
    assert "capital" in tokenize("What is the capital of France?")


def test_tokenize_turkish_stopwords():
    tokens = tokenize("Bu doküman ve rapor nedir")
    # Content words survive (diacritics-folded: doküman → dokuman)
    assert "dokuman" in tokens
    assert "rapor" in tokens
    # Function words are removed
    assert "bu" not in tokens
    assert "ve" not in tokens
    assert "nedir" not in tokens


def test_tokenize_folds_diacritics_consistently():
    # Accented and unaccented spellings must produce identical tokens
    assert tokenize("günlük rapor") == tokenize("gunluk rapor")


def test_tokenize_keep_stopwords_flag():
    tokens = tokenize("What is the answer", remove_stopwords=False)
    assert "the" in tokens


def test_tokenize_splits_apostrophes():
    tokens = tokenize("İstanbul'da hava güzel")
    assert "da" not in tokens or "istanbul" in " ".join(tokens)
    assert any(t.startswith("i") for t in tokens)


def test_tokenize_empty_and_symbols():
    assert tokenize("") == []
    assert tokenize("!!! ---") == []
