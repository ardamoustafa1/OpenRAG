import re
from typing import Any, Dict, List

from app.rag.tokenization import tokenize

# Inline citation markers the LLM is instructed to emit:
#   [Kaynak: Doc.pdf, Bölüm: Giriş]  /  [Source: Doc.pdf, Section: Intro]
_MARKER_RE = re.compile(
    r"\[(?:Kaynak|Source):\s*(?P<doc>[^,\]]+?)\s*(?:,\s*(?:Bölüm|Section):\s*(?P<section>[^\]]+?)\s*)?\]",
    re.IGNORECASE,
)

# Sentence boundary — mirrors the chunking splitter.
_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+|\n+")

# Sentences shorter than this many content tokens are skipped when scoring
# groundedness (greetings, connectives, "Elbette:" style fillers).
_MIN_SENTENCE_TOKENS = 4


class CitationService:
    """
    Structures source citations for the frontend UI and verifies that the
    generated answer is grounded in the retrieved context.
    """

    def format_sources(self, used_chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Transforms the internal used_chunks structure into a clean, frontend-ready
        source array.
        """
        sources = []
        for chunk in used_chunks:
            sources.append(
                {
                    "chunk_id": chunk.get("id"),
                    "document_name": chunk.get("document_name"),
                    "section": chunk.get("section_title"),
                    "text_preview": chunk.get("original_text", "")[:200]
                    + "...",  # Snippet
                }
            )

        # Optional: Deduplicate sources by document if the UI prefers document-level grouping
        return sources

    def parse_inline_markers(self, response_text: str) -> List[Dict[str, str | None]]:
        """Extract explicit [Kaynak:/Source:] markers emitted by the LLM."""
        markers = []
        for match in _MARKER_RE.finditer(response_text):
            markers.append(
                {
                    "document_name": match.group("doc").strip(),
                    "section": (match.group("section") or "").strip() or None,
                }
            )
        return markers

    def match_sentences_to_sources(
        self,
        response_text: str,
        used_chunks: List[Dict[str, Any]],
        min_overlap: float = 0.5,
    ) -> Dict[str, Any]:
        """
        Match each generated sentence to its best-supporting source chunk via
        token-recall overlap (share of the sentence's content tokens that
        appear in the chunk). Returns per-sentence citations and an overall
        groundedness ratio in [0, 1].

        A sentence counts as grounded if its token recall against some chunk
        meets `min_overlap`, or if it carries an explicit inline marker that
        names a known source document.
        """
        known_docs = {
            str(chunk.get("document_name", "")).casefold()
            for chunk in used_chunks
            if chunk.get("document_name")
        }
        chunk_tokens: list[set[str]] = [
            set(tokenize(chunk.get("original_text") or chunk.get("text", "")))
            for chunk in used_chunks
        ]

        citations: list[dict[str, Any]] = []
        scored_sentences = 0
        grounded_sentences = 0

        sentences = [s.strip() for s in _SENTENCE_RE.split(response_text) if s.strip()]
        for idx, sentence in enumerate(sentences):
            # Explicit inline marker naming a known document → grounded
            markers = self.parse_inline_markers(sentence)
            has_valid_marker = any(
                m["document_name"] and m["document_name"].casefold() in known_docs
                for m in markers
            )

            # Score lexical support against every chunk
            bare_sentence = _MARKER_RE.sub("", sentence)
            tokens = set(tokenize(bare_sentence))
            if len(tokens) < _MIN_SENTENCE_TOKENS and not has_valid_marker:
                continue

            best_idx, best_overlap = -1, 0.0
            for c_idx, c_tokens in enumerate(chunk_tokens):
                if not tokens or not c_tokens:
                    continue
                overlap = len(tokens & c_tokens) / len(tokens)
                if overlap > best_overlap:
                    best_idx, best_overlap = c_idx, overlap

            scored_sentences += 1
            is_grounded = has_valid_marker or best_overlap >= min_overlap
            if is_grounded:
                grounded_sentences += 1

            citation: dict[str, Any] = {
                "sentence_index": idx,
                "sentence": sentence,
                "grounded": is_grounded,
                "overlap": round(best_overlap, 4),
            }
            if best_idx >= 0:
                citation["chunk_id"] = used_chunks[best_idx].get("id")
                citation["document_name"] = used_chunks[best_idx].get("document_name")
            citations.append(citation)

        groundedness = (
            grounded_sentences / scored_sentences if scored_sentences else 1.0
        )
        return {
            "annotated_text": response_text,
            "citations": citations,
            "groundedness": round(groundedness, 4),
        }


citation_service = CitationService()
