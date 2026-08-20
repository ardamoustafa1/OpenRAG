import asyncio
from collections import defaultdict
from typing import Any, Dict, List

import structlog
from redis.asyncio import Redis

from app.core.config import settings
from app.rag.bm25_serializer import BM25Serializer
from app.rag.query_understanding import query_understanding
from app.rag.semantic_cache import semantic_cache
from app.rag.sparse_encoder import encode_query
from app.rag.tokenization import tokenize
from app.rag.vector_store import vector_store

logger = structlog.get_logger()

# Weight of the visual (page-image) arm in RRF fusion. Deliberately lower than
# the text arms: visual hits are page-level and complement, not replace, chunk
# retrieval. Overridable via a future RAG_VISUAL_WEIGHT setting.
DEFAULT_VISUAL_WEIGHT = 0.5


class HybridRetriever:
    """
    Combines Dense Retrieval (Qdrant) and Sparse Retrieval (BM25 via Redis cache)
    using Weighted Reciprocal Rank Fusion (RRF), with optional RAG-Fusion
    multi-query expansion and a semantic result cache.

    On each query:
      1. Semantic cache lookup — near-identical recent queries return instantly.
      2. The query is optionally expanded into paraphrases (RAG-Fusion).
      3. Dense Qdrant searches (HyDE-augmented original + paraphrases) and a
         sparse BM25 lookup run in parallel.
      4. When RAG_MULTIMODAL_ENABLED, a third arm searches the page-image
         (ColPali) companion collection in the same gather.
      5. All ranked lists are merged with weighted RRF and boosted by freshness.
    """

    def __init__(self, top_k: int = 50, rrf_k: int = 60):
        self.top_k = top_k
        self.rrf_k = rrf_k
        self.redis_client = Redis.from_url(settings.REDIS_URL)

    async def retrieve_multi(
        self,
        query: str,
        tenant_id: str,
        collection_ids: List[str],
        use_hyde: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Runs `retrieve` independently across several collections and merges
        the results by score, so a query can span more than one knowledge
        base. Collections that error out (e.g. don't exist yet) are skipped
        rather than failing the whole request.
        """
        results = await asyncio.gather(
            *(
                self.retrieve(query, tenant_id, cid, use_hyde=use_hyde)
                for cid in collection_ids
            ),
            return_exceptions=True,
        )

        merged: list[dict[str, Any]] = []
        for cid, res in zip(collection_ids, results, strict=True):
            if isinstance(res, BaseException):
                logger.warning(
                    "Retrieval failed for collection — skipping",
                    collection_id=cid,
                    error=str(res),
                )
                continue
            merged.extend(res)

        merged.sort(key=lambda x: x.get("rrf_score", 0.0), reverse=True)
        return merged[:100]

    async def retrieve(
        self,
        query: str,
        tenant_id: str,
        collection_id: str,
        use_hyde: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Executes hybrid retrieval and fuses results.

        Args:
            query: Natural language user query.
            tenant_id: UUID string for the active tenant.
            collection_id: UUID string for the document collection.
            use_hyde: Whether to use HyDE for query augmentation.

        Returns:
            List of result dicts sorted by fused RRF score (descending).
        """
        col_name = vector_store._collection_name(tenant_id, collection_id)

        try:
            # 1. Generate query embedding (with optional HyDE augmentation)
            query_vector = await query_understanding.generate_hyde_embedding(
                query, tenant_id, use_hyde
            )

            # 2. Semantic cache — skip the whole pipeline for repeated questions
            cached = await semantic_cache.get(col_name, query, query_vector)
            if cached is not None:
                return cached

            # 3. RAG-Fusion: expand the query into paraphrases (best-effort)
            expanded_queries: list[str] = []
            if settings.RAG_MULTI_QUERY_ENABLED:
                expanded_queries = await query_understanding.expand_query(
                    query, tenant_id, settings.RAG_MULTI_QUERY_COUNT
                )

            # 4. Build all retrieval tasks: dense (original + paraphrases) + sparse
            dense_tasks = [self._dense_search(col_name, query_vector)]
            for variant in expanded_queries:
                dense_tasks.append(
                    self._dense_search_by_text(col_name, variant, tenant_id)
                )
            sparse_task = self._sparse_search(col_name, query)

            # Optional third arm: visual (page-image) retrieval. Nothing is
            # created, imported or awaited when the flag is off, so the default
            # deployment pays exactly zero extra cost.
            tasks: list[Any] = [*dense_tasks, sparse_task]
            visual_enabled = settings.RAG_MULTIMODAL_ENABLED
            if visual_enabled:
                tasks.append(self._visual_search(tenant_id, collection_id, query))

            gather_res: list[Any] = list(
                await asyncio.gather(*tasks, return_exceptions=True)
            )
            visual_res_raw = gather_res.pop() if visual_enabled else None
            sparse_res_raw = gather_res[-1]
            dense_res_raws = gather_res[:-1]

            dense_lists: list[list[dict[str, Any]]] = []
            for raw in dense_res_raws:
                if isinstance(raw, Exception):
                    logger.warning(
                        "Dense search failed — proceeding without this query variant",
                        error=str(raw),
                    )
                else:
                    dense_lists.append(raw)

            sparse_results: list[dict[str, Any]] = []
            if isinstance(sparse_res_raw, Exception):
                logger.warning(
                    "Sparse search failed — proceeding with dense only",
                    error=str(sparse_res_raw),
                )
            else:
                sparse_results = sparse_res_raw

            visual_results: list[dict[str, Any]] = []
            if isinstance(visual_res_raw, Exception):
                logger.warning(
                    "Visual search failed — proceeding without visual hits",
                    error=str(visual_res_raw),
                )
            elif visual_res_raw:
                visual_results = visual_res_raw

            # 5. Weighted RRF fusion across all ranked lists
            ranked_lists = [
                (dense_list, settings.RAG_DENSE_WEIGHT) for dense_list in dense_lists
            ]
            ranked_lists.append((sparse_results, settings.RAG_SPARSE_WEIGHT))
            if visual_results:
                ranked_lists.append(
                    (
                        visual_results,
                        getattr(settings, "RAG_VISUAL_WEIGHT", DEFAULT_VISUAL_WEIGHT),
                    )
                )
            fused_results = self._reciprocal_rank_fusion(ranked_lists)

            # 6. Freshness-based metadata boosting
            fused_results = self._apply_metadata_boosting(fused_results)

            logger.info(
                "Hybrid retrieval complete",
                dense_lists=len(dense_lists),
                sparse_hits=len(sparse_results),
                visual_hits=len(visual_results),
                fused_hits=len(fused_results),
                expanded_queries=len(expanded_queries),
                collection=col_name,
            )

            # Return top 100 max after fusion
            final_results = fused_results[:100]

            # 7. Populate the semantic cache for future near-identical queries
            await semantic_cache.set(col_name, query, query_vector, final_results)

            return final_results

        except Exception as e:
            logger.error("Hybrid retrieval failed", error=str(e), collection=col_name)
            raise

    # ─── Private Retrieval Methods ─────────────────────────────────────────────

    async def _dense_search(
        self, collection_name: str, query_vector: list[float]
    ) -> List[Dict[str, Any]]:
        """Qdrant dense vector search."""
        hits = await vector_store.client.search(  # type: ignore[attr-defined]
            collection_name=collection_name,
            query_vector=query_vector,
            limit=self.top_k,
            with_payload=True,
        )
        return [
            {"id": hit.id, "score": hit.score, "payload": hit.payload} for hit in hits
        ]

    async def _dense_search_by_text(
        self, collection_name: str, query_text: str, tenant_id: str
    ) -> List[Dict[str, Any]]:
        """Embed a paraphrased query (no HyDE — keep expansion cheap) and search."""
        vector = await query_understanding.generate_hyde_embedding(
            query_text, tenant_id, use_hyde=False
        )
        return await self._dense_search(collection_name, vector)

    async def _visual_search(
        self, tenant_id: str, collection_id: str, query: str
    ) -> List[Dict[str, Any]]:
        """
        Third retrieval arm (RAG_MULTIMODAL_ENABLED only): embed the query with
        the visual model's text tower and search the companion page-image
        collection. Results are page-level points whose payload carries
        `document_id` / `page_number` / `modality="visual"`.

        Best-effort by design — an unavailable model or a tenant that has never
        run visual indexing yields [] rather than failing the query. Note that
        page points carry no chunk `text`, so downstream context building
        should treat `modality == "visual"` payloads as page references.
        """
        # Imported lazily so the (optionally torch-backed) visual module is
        # never touched on the default, text-only path.
        from app.rag.visual import visual_embedder

        if not visual_embedder.is_available:
            return []

        # Model inference is blocking/CPU-GPU bound — keep it off the loop.
        query_vector = await asyncio.to_thread(visual_embedder.embed_query, query)
        if not query_vector:
            return []

        return await vector_store.search_page_vectors(
            tenant_id, collection_id, query_vector, limit=self.top_k
        )

    async def _sparse_search(
        self,
        collection_name: str,
        query: str,
    ) -> List[Dict[str, Any]]:
        """
        Sparse BM25-style search. Prefers Qdrant's native sparse vectors
        (IDF-modified, indexed alongside the dense vectors); falls back to the
        Redis-cached BM25 index for collections created before that schema.
        """
        if settings.RAG_NATIVE_SPARSE_ENABLED:
            try:
                indices, values = encode_query(query)
                if not indices:
                    return []
                results = await vector_store.sparse_search(
                    collection_name, indices, values, self.top_k
                )
                if results:
                    return results
                # Empty could mean a legacy collection without sparse vectors —
                # fall through to the Redis BM25 index.
            except Exception as e:
                logger.warning(
                    "Native sparse search failed — falling back to Redis BM25",
                    error=str(e),
                    collection=collection_name,
                )
        return await self._sparse_search_bm25_cache(collection_name, query)

    async def _sparse_search_bm25_cache(
        self,
        collection_name: str,
        query: str,
    ) -> List[Dict[str, Any]]:
        """
        Legacy sparse path: BM25 over the pre-built index stored in Redis.
        The index is built by the Celery `build_bm25_index` task after each
        document ingestion. Returns an empty list if not yet available.
        """
        cache_key = f"bm25:{collection_name}"
        cached = await self.redis_client.get(cache_key)
        if not cached:
            logger.info(
                "BM25 index not yet available for collection — skipping sparse",
                collection=collection_name,
            )
            return []

        # Deserialize using safe JSON deserialization
        cache_payload = BM25Serializer.from_json(cached)
        bm25 = cache_payload["model"]
        mapping: list[dict[str, Any]] = cache_payload["mapping"]

        # Must match the tokenizer used at index-build time (ingestion_tasks)
        tokenized_query = tokenize(query)
        if not tokenized_query:
            return []
        scores = bm25.get_scores(tokenized_query)

        # Sort by BM25 score descending and take top_k
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)[
            : self.top_k
        ]

        results = []
        for idx, score in ranked:
            if idx < len(mapping) and score > 0:
                entry = mapping[idx]
                results.append(
                    {
                        "id": entry["id"],
                        "score": float(score),
                        "payload": entry.get("payload", {}),
                    }
                )
        return results

    # ─── Fusion & Ranking ──────────────────────────────────────────────────────

    def _reciprocal_rank_fusion(
        self, ranked_lists: list[tuple[List[Dict[str, Any]], float]]
    ) -> List[Dict[str, Any]]:
        """
        Weighted RRF: score(d) = Σ_i  w_i / (k + rank_i(d))
        where k=60 (default) dampens the impact of very high ranks and w_i is
        the per-source weight (dense vs sparse). Documents appearing in
        multiple lists receive additive boosts.
        """
        rrf_scores: dict[str, float] = defaultdict(float)
        items_map: dict[str, dict[str, Any]] = {}

        for results, weight in ranked_lists:
            for rank, item in enumerate(results):
                doc_id = str(item["id"])
                rrf_scores[doc_id] += weight / (self.rrf_k + rank + 1)
                items_map[doc_id] = item["payload"]

        fused = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
        return [
            {"id": doc_id, "rrf_score": score, "payload": items_map[doc_id]}
            for doc_id, score in fused
        ]

    def _apply_metadata_boosting(
        self, results: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Freshness boost: documents created within the last 30 days receive
        a configurable multiplicative boost to their RRF score, surfacing
        recent knowledge above older but semantically similar content.
        """
        from datetime import datetime, timedelta, timezone

        cutoff = datetime.now(timezone.utc) - timedelta(days=30)

        for res in results:
            created_at_str = res["payload"].get("created_at")
            if created_at_str:
                try:
                    created_at = datetime.fromisoformat(str(created_at_str))
                    if created_at.tzinfo is None:
                        created_at = created_at.replace(tzinfo=timezone.utc)
                    if created_at > cutoff:
                        res["rrf_score"] = (
                            res.get("rrf_score", 0.0) * settings.RAG_FRESHNESS_BOOST
                        )
                except (ValueError, TypeError):
                    pass

        return sorted(results, key=lambda x: x.get("rrf_score", 0.0), reverse=True)


retriever = HybridRetriever()
