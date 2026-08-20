import re
from typing import Any

import structlog

from app.llm.token_counter import token_counter

logger = structlog.get_logger()

# Sentence boundary: punctuation followed by whitespace and an upper-case/digit
# start, or a newline. Intentionally simple — works across latin-script
# languages without pulling in a full NLP pipeline.
_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+|\n+")

# Element types carrying tabular structure (see app.rag.extraction).
_TABLE_ELEMENT_TYPES = frozenset({"Table", "TableChunk"})


class ChunkingService:
    """
    Performs Structural and Semantic Chunking on extracted elements.

    Consecutive chunks share `overlap` tokens of trailing context so that
    facts spanning a chunk boundary remain retrievable from both sides.
    """

    def __init__(self, max_tokens: int = 512, overlap: int = 64):
        self.max_tokens = max_tokens
        self.overlap = overlap

    def chunk_elements(
        self, elements: list[dict[str, Any]], document_id: str
    ) -> list[dict[str, Any]]:
        """
        Group elements structurally. If a block exceeds max_tokens, recursive split it.
        """
        chunks: list[dict[str, Any]] = []
        current_chunk_text: list[str] = []
        current_chunk_tokens = 0
        current_section_title = "Unknown"

        for el in elements:
            el_type = el["type"]
            text = el["text"]
            tokens = token_counter.count_tokens(text)

            # Structural logic
            if el_type == "Title":
                # Flush existing chunk before starting new section
                if current_chunk_text:
                    chunks.extend(
                        self._flush_chunk(
                            current_chunk_text, current_section_title, document_id
                        )
                    )
                    current_chunk_text = []
                    current_chunk_tokens = 0
                current_section_title = text
                # We can add Title to the next chunk's start
                current_chunk_text.append(text)
                current_chunk_tokens += tokens
                continue

            if el_type in _TABLE_ELEMENT_TYPES:
                # Flush existing
                if current_chunk_text:
                    chunks.extend(
                        self._flush_chunk(
                            current_chunk_text, current_section_title, document_id
                        )
                    )
                    current_chunk_text = []
                    current_chunk_tokens = 0

                # Structured HTML rendering of the table, when the extractor
                # was able to infer real rows/columns.
                table_html = el.get("table_html")

                # Tables are kept whole if possible, even if slightly larger
                if tokens > self.max_tokens * 2:
                    # Recursive split table (not ideal but necessary).
                    # The HTML is attached to every resulting fragment so no
                    # part of a split table loses its structure.
                    chunks.extend(
                        self._recursive_split(
                            text,
                            current_section_title,
                            document_id,
                            table_html=table_html,
                        )
                    )
                else:
                    chunks.append(
                        self._build_chunk_dict(
                            text,
                            tokens,
                            current_section_title,
                            document_id,
                            table_html=table_html,
                        )
                    )
                continue

            # Accumulate NarrativeText / ListItem
            if current_chunk_tokens + tokens > self.max_tokens:
                # Flush existing, carrying overlap into the next chunk
                overlap_text = ""
                if current_chunk_text:
                    chunks.extend(
                        self._flush_chunk(
                            current_chunk_text, current_section_title, document_id
                        )
                    )
                    overlap_text = self._tail_overlap("\n\n".join(current_chunk_text))
                    current_chunk_text = []
                    current_chunk_tokens = 0
                    if overlap_text:
                        current_chunk_text.append(overlap_text)
                        current_chunk_tokens = token_counter.count_tokens(overlap_text)

                # If the single element is larger than max_tokens, recursively split it
                if tokens > self.max_tokens:
                    chunks.extend(
                        self._recursive_split(text, current_section_title, document_id)
                    )
                    current_chunk_text = []
                    current_chunk_tokens = 0
                else:
                    current_chunk_text.append(text)
                    current_chunk_tokens += tokens
            else:
                current_chunk_text.append(text)
                current_chunk_tokens += tokens

        # Flush final
        if current_chunk_text:
            chunks.extend(
                self._flush_chunk(
                    current_chunk_text, current_section_title, document_id
                )
            )

        logger.info(
            "Chunking completed", document_id=document_id, total_chunks=len(chunks)
        )
        return chunks

    def _tail_overlap(self, text: str) -> str:
        """
        Return the trailing sentences of `text` totalling up to `overlap` tokens.
        Used to prepend shared context to the next chunk.
        """
        if self.overlap <= 0:
            return ""
        sentences = [s for s in _SENTENCE_RE.split(text) if s and s.strip()]
        tail: list[str] = []
        tail_tokens = 0
        for sentence in reversed(sentences):
            s_tokens = token_counter.count_tokens(sentence)
            if tail_tokens + s_tokens > self.overlap:
                break
            tail.insert(0, sentence)
            tail_tokens += s_tokens
        return " ".join(tail)

    def _flush_chunk(
        self,
        chunk_texts: list[str],
        section_title: str,
        document_id: str,
        table_html: str | None = None,
    ) -> list[dict[str, Any]]:
        joined_text = "\n\n".join(chunk_texts)
        tokens = token_counter.count_tokens(joined_text)
        if tokens > self.max_tokens:
            return self._recursive_split(
                joined_text, section_title, document_id, table_html=table_html
            )
        return [
            self._build_chunk_dict(
                joined_text, tokens, section_title, document_id, table_html=table_html
            )
        ]

    def _recursive_split(
        self,
        text: str,
        section_title: str,
        document_id: str,
        table_html: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Split oversized text by paragraphs, then by sentences, carrying
        `overlap` tokens of trailing context between consecutive chunks.
        """
        parts: list[str] = []
        for paragraph in text.split("\n\n"):
            if token_counter.count_tokens(paragraph) > self.max_tokens:
                # Paragraph itself too big — fall back to sentence granularity
                parts.extend(
                    s for s in _SENTENCE_RE.split(paragraph) if s and s.strip()
                )
            else:
                parts.append(paragraph)

        chunks = []
        curr_text = ""

        for part in parts:
            candidate = curr_text + "\n\n" + part if curr_text else part
            if token_counter.count_tokens(candidate) > self.max_tokens:
                if curr_text:
                    chunks.append(
                        self._build_chunk_dict(
                            curr_text,
                            token_counter.count_tokens(curr_text),
                            section_title,
                            document_id,
                            table_html=table_html,
                        )
                    )
                    overlap_text = self._tail_overlap(curr_text)
                    curr_text = overlap_text + "\n\n" + part if overlap_text else part
                else:
                    curr_text = part
            else:
                curr_text = candidate

        if curr_text:
            chunks.append(
                self._build_chunk_dict(
                    curr_text,
                    token_counter.count_tokens(curr_text),
                    section_title,
                    document_id,
                    table_html=table_html,
                )
            )

        return chunks

    def _build_chunk_dict(
        self,
        text: str,
        tokens: int,
        section_title: str,
        document_id: str,
        table_html: str | None = None,
    ) -> dict[str, Any]:
        chunk: dict[str, Any] = {
            "document_id": document_id,
            "text": text,
            "token_count": tokens,
            "section_title": section_title,
        }
        # Only present for table chunks — keeps non-table chunks unchanged.
        if table_html:
            chunk["table_html"] = table_html
        return chunk


chunking_service = ChunkingService()
