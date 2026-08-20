"""Corrective RAG (CRAG) — grade retrieval, then self-correct.

The base pipeline retrieves, reranks, and generates. CRAG inserts a grading
step: if the best reranked chunk is weak, the query is rewritten and retrieval
is retried once; if it's still weak, the generator is told to abstain rather
than hallucinate. For relational "why/how/compare" questions, the knowledge
graph is used to pull in chunks related to the top hits before grading.

This is the closed loop that turns the groundedness signal from a passive
display metric into an active retrieval improvement.

All the moving parts (multi-query rewrite, hybrid retrieve, rerank, graph
expansion) already exist; this module orchestrates them and reports what it
did so the API can stream that transparency to the client.
"""

import re
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.core.config import settings
from app.rag.citation import citation_service
from app.rag.context_builder import context_builder
from app.rag.graph import graph_service
from app.rag.query_understanding import query_understanding
from app.rag.reranking import reranker
from app.rag.retrieval import retriever
from app.rag.vector_store import vector_store

logger = structlog.get_logger()

# Relational cues that benefit from graph expansion (English + Turkish).
_RELATIONAL_RE = re.compile(
    r"\b(why|how|because|impact|affect|relationship|related|compare|"
    r"neden|niçin|niye|nasıl|etkiledi|etkiler|ilişki|ilgili|karşılaştır)\b",
    re.IGNORECASE,
)


@dataclass
class RetrievalOutcome:
    used_chunks: list[dict[str, Any]]
    context_str: str
    sources: list[dict[str, Any]]
    confidence: float | None
    abstain: bool = False
    actions: list[str] = field(default_factory=list)


class CorrectiveRetriever:
    def __init__(self) -> None:
        self.min_score = settings.RAG_CRAG_MIN_SCORE
        self.abstain_score = settings.RAG_CRAG_ABSTAIN_SCORE

    @staticmethod
    def _is_relational(query: str) -> bool:
        return bool(_RELATIONAL_RE.search(query))

    @staticmethod
    def _confidence(reranked: list[dict[str, Any]]) -> float | None:
        """
        Grade retrieval by the top reranker score. Returns None when the
        reranker is disabled (no scores) — CRAG then can't grade and is
        skipped rather than misfiring on a missing signal.
        """
        scores = [c["rerank_score"] for c in reranked if "rerank_score" in c]
        return max(scores) if scores else None

    async def _retrieve_and_rank(
        self,
        query: str,
        tenant_id: str,
        collection_id: str | None,
        collection_ids: list[str] | None,
        db: Any,
    ) -> list[dict[str, Any]]:
        if collection_ids:
            retrieved = await retriever.retrieve_multi(
                query=query,
                tenant_id=tenant_id,
                collection_ids=collection_ids,
            )
        elif collection_id:
            retrieved = await retriever.retrieve(
                query=query,
                tenant_id=tenant_id,
                collection_id=collection_id,
            )
        else:
            raise ValueError(
                "corrective_retriever.run requires collection_id or collection_ids"
            )

        # Graph expansion for relational questions: pull chunks sharing entities
        # with the top hits, so the reranker can consider them too.
        if settings.RAG_GRAPH_ENABLED and db is not None and self._is_relational(query):
            # For simplicity, graph expansion only uses the primary collection_id if provided
            if collection_id:
                expanded = await self._graph_expand(
                    retrieved, tenant_id, collection_id, db
                )
                retrieved = expanded

        return await reranker.arerank(query=query, retrieved_chunks=retrieved, top_k=10)

    async def _graph_expand(
        self,
        retrieved: list[dict[str, Any]],
        tenant_id: str,
        collection_id: str,
        db: Any,
    ) -> list[dict[str, Any]]:
        seed_ids = [str(c["id"]) for c in retrieved[:5] if c.get("id")]
        try:
            neighbor_ids = await graph_service.neighbor_point_ids(
                db, collection_id, seed_ids, settings.RAG_GRAPH_MAX_NEIGHBORS
            )
            if neighbor_ids:
                col_name = vector_store._collection_name(tenant_id, collection_id)
                neighbors = await vector_store.retrieve_points(col_name, neighbor_ids)
                seen_ids = {str(c["id"]) for c in retrieved}
                for n in neighbors:
                    if str(n["id"]) not in seen_ids:
                        retrieved.append(n)
            return retrieved
        except Exception as e:
            logger.warning("Graph expansion failed", error=str(e))
            return retrieved

    async def run(
        self,
        query: str,
        tenant_id: str,
        collection_id: str | None = None,
        collection_ids: list[str] | None = None,
        db: Any = None,
        max_context_tokens: int = 4000,
    ) -> RetrievalOutcome:
        actions: list[str] = []

        reranked = await self._retrieve_and_rank(
            query, tenant_id, collection_id, collection_ids, db
        )
        confidence = self._confidence(reranked)

        # Corrective retry: weak retrieval → rewrite the query and try again.
        if (
            settings.RAG_CRAG_ENABLED
            and confidence is not None
            and confidence < self.min_score
        ):
            variants = await query_understanding.expand_query(query, tenant_id, 1)
            if variants:
                actions.append("query_rewrite_retry")
                retry = await self._retrieve_and_rank(
                    variants[0], tenant_id, collection_id, collection_ids, db
                )
                retry_conf = self._confidence(retry)
                if retry_conf is not None and retry_conf > (confidence or 0):
                    reranked, confidence = retry, retry_conf

        abstain = (
            settings.RAG_CRAG_ENABLED
            and confidence is not None
            and confidence < self.abstain_score
        )
        if abstain:
            actions.append("abstain_low_confidence")

        used_chunks, context_str = context_builder.build_context(
            reranked, max_context_tokens=max_context_tokens
        )
        sources = citation_service.format_sources(used_chunks)

        return RetrievalOutcome(
            used_chunks=used_chunks,
            context_str=context_str,
            sources=sources,
            confidence=confidence,
            abstain=abstain,
            actions=actions,
        )


corrective_retriever = CorrectiveRetriever()
