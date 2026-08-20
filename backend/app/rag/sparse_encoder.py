"""BM25-style sparse vector encoding for Qdrant native hybrid search.

Documents are encoded as {term-hash: saturated-TF} sparse vectors; queries as
{term-hash: 1.0}. IDF weighting is applied server-side by Qdrant via the
`Modifier.IDF` sparse vector config, so the encoder only handles the TF part
of the BM25 formula.

Term indices use CRC32 (stable across processes and machines — unlike
Python's built-in hash()), masked to 31 bits for Qdrant's uint32 index space.
"""

import zlib
from collections import Counter, defaultdict

from app.rag.tokenization import tokenize

# Name of the sparse vector field in Qdrant collections.
SPARSE_VECTOR_NAME = "text_sparse"

# BM25 TF-saturation parameters (standard defaults).
_K1 = 1.2
_B = 0.75
# Fixed average-document-length prior: actual per-collection averages aren't
# known at encode time, and chunks are capped at 512 tokens anyway.
_AVG_DOC_TOKENS = 256.0


def _term_index(token: str) -> int:
    return zlib.crc32(token.encode("utf-8")) & 0x7FFFFFFF


def encode_document(text: str) -> tuple[list[int], list[float]]:
    """Encode a chunk for indexing: saturated term frequencies per term hash."""
    tokens = tokenize(text)
    if not tokens:
        return [], []

    doc_len = len(tokens)
    norm = _K1 * (1.0 - _B + _B * doc_len / _AVG_DOC_TOKENS)

    # Aggregate by index so rare CRC32 collisions merge instead of duplicating
    weights: dict[int, float] = defaultdict(float)
    for token, tf in Counter(tokens).items():
        weights[_term_index(token)] += tf * (_K1 + 1.0) / (tf + norm)

    indices = sorted(weights)
    return indices, [weights[i] for i in indices]


def encode_query(text: str) -> tuple[list[int], list[float]]:
    """Encode a query: each unique term contributes 1.0 (IDF applied by Qdrant)."""
    indices = sorted({_term_index(token) for token in tokenize(text)})
    return indices, [1.0] * len(indices)
