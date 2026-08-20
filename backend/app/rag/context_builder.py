from typing import Any, Dict, List

from app.llm.token_counter import token_counter
from app.rag.tokenization import tokenize


class ContextBuilder:
    """
    Builds the final prompt context from reranked chunks.
    Handles near-duplicate removal and context window limits.
    """

    def __init__(self, sim_threshold: float = 0.85, shingle_size: int = 3):
        self.sim_threshold = sim_threshold
        self.shingle_size = shingle_size

    def build_context(
        self, reranked_chunks: List[Dict[str, Any]], max_context_tokens: int
    ) -> tuple[List[Dict[str, Any]], str]:
        """
        Deduplicates chunks, fits them into max_context_tokens, and formats them.
        Returns the finalized list of used chunks and the formatted context string.
        """
        deduped = self._deduplicate(reranked_chunks)

        final_chunks = []
        current_tokens = 0

        for chunk in deduped:
            payload = chunk.get("payload", {})
            text = payload.get("text", "")

            # Approximation of token cost for the formatting block + text
            # Format: [Kaynak: doc_name, Bölüm: section_title] \n text
            doc_name = payload.get("document_name", "Unknown")
            section_title = payload.get("section_title", "General")

            # Table chunks carry their structured HTML alongside the
            # flattened text (see app.rag.extraction/chunking) — pass the
            # real row/column structure to the model instead of the
            # flattened run-on text, so it can actually read the table.
            table_html = payload.get("table_html")
            body = f"{text}\n\n{table_html}" if table_html else text

            chunk_str = f"[Kaynak: {doc_name}, Bölüm: {section_title}]\n{body}"
            c_tokens = token_counter.count_tokens(chunk_str)

            if current_tokens + c_tokens <= max_context_tokens:
                final_chunks.append(
                    {
                        "id": chunk.get("id"),
                        "text": chunk_str,
                        "document_name": doc_name,
                        "section_title": section_title,
                        "original_text": text,
                    }
                )
                current_tokens += c_tokens
            else:
                # Stop adding once limit is reached
                break

        # Format the final string
        context_string = "\n\n".join([c["text"] for c in final_chunks])

        return final_chunks, context_string

    def _shingles(self, text: str) -> set[tuple[str, ...]]:
        """Token n-gram shingles used for Jaccard near-duplicate detection."""
        tokens = tokenize(text, remove_stopwords=False)
        if len(tokens) < self.shingle_size:
            return {tuple(tokens)} if tokens else set()
        return {
            tuple(tokens[i : i + self.shingle_size])
            for i in range(len(tokens) - self.shingle_size + 1)
        }

    def _deduplicate(self, chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Removes near-duplicate chunks via Jaccard similarity over token
        shingles. Chunks are processed in ranked order, so when two chunks
        overlap heavily the better-ranked one is kept.
        """
        kept_shingles: list[set[tuple[str, ...]]] = []
        deduped = []

        for chunk in chunks:
            text = chunk.get("payload", {}).get("text", "").strip()
            if not text:
                continue

            shingles = self._shingles(text)
            is_duplicate = False
            for seen in kept_shingles:
                union = len(shingles | seen)
                if union == 0:
                    continue
                jaccard = len(shingles & seen) / union
                if jaccard >= self.sim_threshold:
                    is_duplicate = True
                    break

            if not is_duplicate:
                kept_shingles.append(shingles)
                deduped.append(chunk)

        return deduped


context_builder = ContextBuilder()
