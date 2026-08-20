import re

import langdetect
import numpy as np
import structlog

from app.core.config import settings
from app.llm.client import llm_client

logger = structlog.get_logger()

# Intent detection patterns — multilingual (English + Turkish), checked in order.
# Deterministic and fast: no LLM round-trip on the hot retrieval path.
_INTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "summarize",
        re.compile(
            r"\b(summar(y|ize|ise)|tl;?dr|overview|özet(le)?|özetler)\b", re.IGNORECASE
        ),
    ),
    (
        "compare",
        re.compile(
            r"\b(compare|comparison|versus|vs\.?|difference between|fark(ı|lar)|karşılaştır)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "list",
        re.compile(
            r"\b(list|enumerate|what are (all|the)|listele|sırala|hangileri)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "procedural",
        re.compile(
            r"\b(how (do|can|to)|steps? to|guide|nasıl|adım(lar)?)\b", re.IGNORECASE
        ),
    ),
]


class QueryUnderstandingService:
    """
    Handles preprocessing of user queries before retrieval:
    language detection, intent classification, HyDE embeddings,
    and multi-query expansion (RAG-Fusion).
    """

    def detect_language(self, query: str) -> str:
        """Detect the language of the query."""
        try:
            return langdetect.detect(query)  # type: ignore[no-any-return]
        except Exception:
            return "unknown"

    def classify_intent(self, query: str) -> str:
        """
        Classify query intent (question, summarize, compare, list, procedural).
        Rule-based and multilingual — deterministic, zero latency, testable.
        """
        for intent, pattern in _INTENT_PATTERNS:
            if pattern.search(query):
                return intent
        return "question"

    async def generate_hyde_embedding(
        self, query: str, tenant_id: str, use_hyde: bool = True
    ) -> list[float]:
        """
        Generates an embedding for the query. If HyDE is enabled, it generates a hypothetical answer,
        embeds it, and averages it with the query embedding.
        """
        # Step 1: Embed the original query
        query_embedding = await llm_client.aembed(
            model=settings.EMBEDDING_MODEL,
            input_text=query,
            tenant_id=tenant_id,
        )

        if not use_hyde:
            return self._normalize(query_embedding)

        # Step 2: Generate hypothetical document
        try:
            prompt = f"Please write a passage that answers the following question. Do not include introductory filler.\nQuestion: {query}\nAnswer:"
            messages = [{"role": "user", "content": prompt}]

            response = await llm_client.achat(
                model=settings.HYDE_MODEL,
                messages=messages,
                tenant_id=tenant_id,
                temperature=0.7,
                max_tokens=256,
            )

            hypothetical_doc = response.choices[0].message.content

            # Step 3: Embed the hypothetical document
            doc_embedding = await llm_client.aembed(
                model=settings.EMBEDDING_MODEL,
                input_text=hypothetical_doc,
                tenant_id=tenant_id,
            )

            # Step 4: Combine (Weighted Average)
            q_vec = np.array(query_embedding, dtype=np.float32)
            d_vec = np.array(doc_embedding, dtype=np.float32)

            # We weight the actual query slightly higher than the hallucinated document
            combined = (0.6 * q_vec) + (0.4 * d_vec)

            return self._normalize(combined.tolist())

        except Exception as e:
            logger.warning(
                "HyDE generation failed, falling back to standard query embedding",
                error=str(e),
            )
            return self._normalize(query_embedding)

    async def expand_query(self, query: str, tenant_id: str, count: int) -> list[str]:
        """
        RAG-Fusion query expansion: generate `count` alternative phrasings of
        the query in the same language. Returns [] on any failure so retrieval
        degrades gracefully to single-query mode.
        """
        if count <= 0:
            return []
        try:
            prompt = (
                "Rewrite the following search query in "
                f"{count} different ways that preserve its meaning. "
                "Answer in the SAME language as the query. "
                "Output ONLY the rewritten queries, one per line, no numbering.\n"
                f"Query: {query}"
            )
            response = await llm_client.achat(
                model=settings.HYDE_MODEL,
                messages=[{"role": "user", "content": prompt}],
                tenant_id=tenant_id,
                temperature=0.8,
                max_tokens=200,
            )
            content = response.choices[0].message.content or ""
            variants = []
            for line in content.splitlines():
                cleaned = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip()
                if cleaned and cleaned.casefold() != query.casefold():
                    variants.append(cleaned)
            return variants[:count]
        except Exception as e:
            logger.warning(
                "Query expansion failed — using original query only", error=str(e)
            )
            return []

    def _normalize(self, vector: list[float]) -> list[float]:
        """L2 normalize a vector."""
        vec = np.array(vector, dtype=np.float32)
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        return vec.tolist()  # type: ignore[no-any-return]


query_understanding = QueryUnderstandingService()
