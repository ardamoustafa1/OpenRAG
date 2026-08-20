"""Contextual Retrieval — Anthropic-style chunk situating.

Each chunk is embedded and BM25-indexed in isolation, which loses the
surrounding context ("the revenue grew 3%" — whose revenue? which quarter?).
Before embedding, we ask a cheap LOCAL model to write a 1-2 sentence situating
prefix that anchors the chunk within its document, then index the
`context + chunk` text. Anthropic's published results show this cuts
retrieval-failure rate substantially.

Cost control: instead of resending the whole document per chunk (Anthropic
relies on prompt caching, which local Ollama/vLLM setups may not have), we
pass a bounded document *overview* (title + head of the document) once per
call. This keeps per-chunk cost roughly constant regardless of document size.

The situating prefix is stored on `chunk["context"]` and the combined text on
`chunk["contextualized_text"]`; the original `chunk["text"]` is left intact so
citations and the UI still show the verbatim source passage.
"""

import asyncio
from typing import Any

import structlog

from app.core.config import settings
from app.llm.client import llm_client

logger = structlog.get_logger()

_PROMPT_TEMPLATE = (
    "You are indexing a document for search. Below is an overview of the "
    "document, then a specific chunk taken from it.\n\n"
    "<document_overview>\n{overview}\n</document_overview>\n\n"
    "<chunk>\n{chunk}\n</chunk>\n\n"
    "Write 1-2 short sentences that situate this chunk within the document so "
    "it can be understood and retrieved on its own: what section/topic it "
    "belongs to and what it is about. Answer in the SAME language as the "
    "chunk. Output ONLY the situating sentences, nothing else."
)


class ContextualEnricher:
    """Generates situating context for chunks before embedding/indexing."""

    def __init__(self) -> None:
        self.model = settings.RAG_CONTEXTUAL_MODEL
        self.max_doc_chars = settings.RAG_CONTEXTUAL_MAX_DOC_CHARS
        self.concurrency = settings.RAG_CONTEXTUAL_CONCURRENCY

    def _document_overview(self, chunks: list[dict[str, Any]]) -> str:
        """
        Build a bounded overview from the head of the document. Chunks arrive
        in document order, so concatenating their text until the char budget
        is hit yields a representative opening slice.
        """
        parts: list[str] = []
        total = 0
        for chunk in chunks:
            text = chunk.get("text", "")
            if not text:
                continue
            parts.append(text)
            total += len(text)
            if total >= self.max_doc_chars:
                break
        overview = "\n\n".join(parts)
        return overview[: self.max_doc_chars]

    async def enrich_chunks(
        self, chunks: list[dict[str, Any]], tenant_id: str
    ) -> list[dict[str, Any]]:
        """
        Populate `context` and `contextualized_text` on each chunk. On any
        failure for a given chunk, it falls back to the original text so
        ingestion never breaks — contextual enrichment is a quality boost,
        not a correctness dependency.
        """
        if not settings.RAG_CONTEXTUAL_ENABLED or not chunks:
            for chunk in chunks:
                chunk.setdefault("contextualized_text", chunk.get("text", ""))
            return chunks

        overview = self._document_overview(chunks)
        semaphore = asyncio.Semaphore(self.concurrency)

        async def _one(chunk: dict[str, Any]) -> None:
            async with semaphore:
                context = await self._situate(
                    chunk.get("text", ""), overview, tenant_id
                )
            chunk["context"] = context
            if context:
                chunk["contextualized_text"] = f"{context}\n\n{chunk.get('text', '')}"
            else:
                chunk["contextualized_text"] = chunk.get("text", "")

        await asyncio.gather(*(_one(c) for c in chunks))

        enriched = sum(1 for c in chunks if c.get("context"))
        logger.info(
            "Contextual enrichment complete",
            total_chunks=len(chunks),
            enriched=enriched,
            model=self.model,
        )
        return chunks

    async def _situate(self, chunk_text: str, overview: str, tenant_id: str) -> str:
        """Return a situating prefix for one chunk, or "" on failure/empty."""
        if not chunk_text.strip():
            return ""
        try:
            prompt = _PROMPT_TEMPLATE.format(overview=overview, chunk=chunk_text)
            response = await llm_client.achat(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                tenant_id=tenant_id,
                temperature=0.0,
                max_tokens=120,
            )
            content = response.choices[0].message.content or ""
            return content.strip()
        except Exception as e:
            logger.warning(
                "Chunk situating failed — indexing chunk without context",
                error=str(e),
            )
            return ""


contextual_enricher = ContextualEnricher()
