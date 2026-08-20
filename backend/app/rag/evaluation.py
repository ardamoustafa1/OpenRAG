"""Deterministic, offline retrieval-quality metrics.

These metrics need only ranked result IDs and relevance judgments — no LLM,
no API keys — so they can run in CI on every commit against a golden dataset.
LLM-as-a-judge metrics (faithfulness etc.) live in tests/rag_evaluation and
complement, not replace, these.
"""

import math
from dataclasses import dataclass


@dataclass
class RetrievalReport:
    hit_rate: float
    mrr: float
    ndcg: float
    k: int
    num_queries: int
    context_precision: float = 0.0
    context_recall: float = 0.0


def hit_rate_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """1.0 if any relevant document appears in the top-k, else 0.0."""
    if not relevant_ids:
        return 0.0
    return 1.0 if any(doc_id in relevant_ids for doc_id in ranked_ids[:k]) else 0.0


def reciprocal_rank(ranked_ids: list[str], relevant_ids: set[str]) -> float:
    """1/rank of the first relevant document (0.0 if none retrieved)."""
    for rank, doc_id in enumerate(ranked_ids, start=1):
        if doc_id in relevant_ids:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """Binary-relevance nDCG@k."""
    if not relevant_ids:
        return 0.0
    dcg = sum(
        1.0 / math.log2(rank + 1)
        for rank, doc_id in enumerate(ranked_ids[:k], start=1)
        if doc_id in relevant_ids
    )
    ideal_hits = min(len(relevant_ids), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg > 0 else 0.0


def precision_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """
    Context precision@k: share of the retrieved top-k chunks that are relevant.

    Deduplicates the ranked list first — a retriever returning the same chunk
    twice must not be rewarded for it. The denominator is the number of
    *retrieved* items (capped at k), so a retriever that returns fewer than k
    results is not penalised for the empty slots.
    """
    if not relevant_ids:
        return 0.0
    retrieved = _dedupe(ranked_ids)[:k]
    if not retrieved:
        return 0.0
    hits = sum(1 for doc_id in retrieved if doc_id in relevant_ids)
    return hits / len(retrieved)


def recall_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """
    Context recall@k: share of the ground-truth relevant chunks that made it
    into the retrieved top-k.
    """
    if not relevant_ids:
        return 0.0
    retrieved = set(_dedupe(ranked_ids)[:k])
    return len(retrieved & relevant_ids) / len(relevant_ids)


def _dedupe(ranked_ids: list[str]) -> list[str]:
    """Order-preserving de-duplication of a ranked ID list."""
    seen: set[str] = set()
    out: list[str] = []
    for doc_id in ranked_ids:
        if doc_id not in seen:
            seen.add(doc_id)
            out.append(doc_id)
    return out


def evaluate_retrieval(
    cases: list[tuple[list[str], set[str]]], k: int = 10
) -> RetrievalReport:
    """
    Aggregate metrics over (ranked_ids, relevant_ids) query cases.
    Raises ValueError on an empty case list — an empty eval passing silently
    would hide a broken golden dataset.
    """
    if not cases:
        raise ValueError("evaluate_retrieval requires at least one query case")

    n = len(cases)
    return RetrievalReport(
        hit_rate=sum(hit_rate_at_k(r, rel, k) for r, rel in cases) / n,
        mrr=sum(reciprocal_rank(r, rel) for r, rel in cases) / n,
        ndcg=sum(ndcg_at_k(r, rel, k) for r, rel in cases) / n,
        k=k,
        num_queries=n,
        context_precision=sum(precision_at_k(r, rel, k) for r, rel in cases) / n,
        context_recall=sum(recall_at_k(r, rel, k) for r, rel in cases) / n,
    )
