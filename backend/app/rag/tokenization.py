"""Shared tokenization for sparse (BM25) indexing and querying.

The index builder (Celery task) and the query-time sparse search MUST use the
same tokenizer, otherwise scores degrade silently. This module is the single
source of truth for that tokenization.
"""

import re
import unicodedata

# Unicode-aware word pattern: letters/digits sequences, keeps intra-word
# apostrophes out (Turkish "İstanbul'da" -> ["istanbul", "da"]).
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _normalize(text: str) -> str:
    """NFKC-normalize, casefold, and strip combining marks.

    casefold() (not lower()) handles Turkish dotted/dotless I and full-width
    case mappings correctly — but maps 'İ' to 'i' + COMBINING DOT ABOVE, which
    the word regex would split on. Folding diacritics fixes that and makes
    matching accent-insensitive ('günlük' ≈ 'gunluk') on BOTH the index and
    query side.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    decomposed = unicodedata.normalize("NFKD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    # Dotless 'ı' is a standalone letter (not a combining sequence), so NFKD
    # leaves it alone — map it explicitly for hazırlandı ≈ hazirlandi matching.
    return stripped.translate(_LETTER_FOLD)


# Letters that don't decompose under NFKD but should fold for search.
_LETTER_FOLD = str.maketrans({"ı": "i", "ø": "o", "đ": "d", "ł": "l", "æ": "ae"})


# Minimal multilingual stopword list (English + Turkish function words).
# Kept deliberately small: BM25's IDF already down-weights frequent terms,
# this only removes tokens that add pure noise to short queries.
# Entries are stored diacritics-folded to match the folded token stream.
# "şu" is intentionally absent — folded it collides with "su" (water),
# a real content word.
_STOPWORDS = frozenset(
    _normalize(w)
    for w in {
        # English
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        # Turkish
        "acaba",
        "ama",
        "ancak",
        "bir",
        "bu",
        "da",
        "de",
        "gibi",
        "hangi",
        "için",
        "ile",
        "mi",
        "mu",
        "mü",
        "mı",
        "nasıl",
        "ne",
        "nedir",
        "niye",
        "ve",
        "veya",
        "ya",
    }
)


def tokenize(text: str, remove_stopwords: bool = True) -> list[str]:
    """Tokenize text for BM25 indexing/search. See _normalize for details."""
    tokens = _WORD_RE.findall(_normalize(text))
    if remove_stopwords:
        tokens = [t for t in tokens if t not in _STOPWORDS]
    return tokens
