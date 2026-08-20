import uuid
from typing import Any

import structlog
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    Modifier,
    PayloadSchemaType,
    PointStruct,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

from app.core.config import settings
from app.rag.sparse_encoder import SPARSE_VECTOR_NAME, encode_document

# Qdrant's default (unnamed) dense vector is addressed by the empty-string name
# when points carry additional named vectors.
DENSE_VECTOR_NAME = ""

# Suffix for the companion collection holding rendered *page image* vectors
# (visual / ColPali retrieval). Kept separate from the text collection because
# the vector size, distance semantics (MAX_SIM late interaction) and point
# granularity (page, not chunk) all differ.
VISUAL_COLLECTION_SUFFIX = "_visual"

logger = structlog.get_logger()


class VectorStoreService:
    """
    Qdrant integration for tenant-isolated vector storage.
    """

    def __init__(self) -> None:
        self.client = AsyncQdrantClient(
            url=f"http://{settings.QDRANT_HOST}:{settings.QDRANT_PORT}",
            check_compatibility=False,
            # If QDRANT_API_KEY is an empty string or None, don't pass it or pass None
        )

    def _collection_name(self, tenant_id: str, collection_id: str) -> str:
        # e.g. tenant_123e4567_col_890e1234
        return f"tenant_{str(tenant_id).replace('-', '')}_col_{str(collection_id).replace('-', '')}"

    async def ensure_collection(
        self, tenant_id: str, collection_id: str, vector_size: int = 1024
    ) -> None:
        """Creates the collection if it doesn't exist."""
        col_name = self._collection_name(tenant_id, collection_id)
        try:
            exists = await self.client.collection_exists(col_name)
            if not exists:
                sparse_config = None
                if settings.RAG_NATIVE_SPARSE_ENABLED:
                    # IDF is computed server-side; the encoder only supplies TF
                    sparse_config = {
                        SPARSE_VECTOR_NAME: SparseVectorParams(modifier=Modifier.IDF)
                    }
                await self.client.create_collection(
                    collection_name=col_name,
                    vectors_config=VectorParams(
                        size=vector_size, distance=Distance.COSINE
                    ),
                    sparse_vectors_config=sparse_config,
                )
                # Create payload index for fast document_id filtering
                await self.client.create_payload_index(
                    collection_name=col_name,
                    field_name="document_id",
                    field_schema=PayloadSchemaType.KEYWORD,
                )
                logger.info("Created Qdrant collection", collection_name=col_name)
        except Exception as e:
            logger.error("Failed to ensure Qdrant collection", error=str(e))
            raise

    async def delete_collection(self, tenant_id: str, collection_id: str) -> None:
        """Deletes a collection from Qdrant."""
        col_name = self._collection_name(tenant_id, collection_id)
        try:
            if await self.client.collection_exists(col_name):
                await self.client.delete_collection(collection_name=col_name)
                logger.info("Deleted Qdrant collection", collection_name=col_name)
        except Exception as e:
            logger.error("Failed to delete Qdrant collection", error=str(e))
            raise

    async def upsert_chunks(
        self, tenant_id: str, collection_id: str, chunks: list[dict[str, Any]]
    ) -> None:
        """Uploads a batch of chunks to the specific tenant collection."""
        if not chunks:
            return

        col_name = self._collection_name(tenant_id, collection_id)

        # We need to know the vector size from the first chunk to ensure collection
        vector_size = len(chunks[0]["embedding"])
        await self.ensure_collection(tenant_id, collection_id, vector_size)

        use_sparse = settings.RAG_NATIVE_SPARSE_ENABLED
        points = self._build_points(chunks, use_sparse)

        try:
            await self.client.upsert(collection_name=col_name, points=points)
        except Exception as e:
            if use_sparse:
                # Collections created before the sparse-vector schema reject
                # named sparse vectors — retry dense-only so ingestion never
                # breaks on legacy collections (Redis BM25 covers sparse there).
                logger.warning(
                    "Sparse upsert failed — retrying dense-only (legacy collection?)",
                    error=str(e),
                    collection_name=col_name,
                )
                points = self._build_points(chunks, use_sparse=False)
                await self.client.upsert(collection_name=col_name, points=points)
            else:
                logger.error("Failed to upsert points to Qdrant", error=str(e))
                raise

        logger.info(
            "Upserted chunks to Qdrant", count=len(points), collection_name=col_name
        )

    def _build_points(
        self, chunks: list[dict[str, Any]], use_sparse: bool
    ) -> list[PointStruct]:
        points = []
        for chunk in chunks:
            # Reuse the point ID assigned upstream (so the knowledge graph
            # references the same chunk identity); fall back to a fresh one.
            point_id = chunk.get("qdrant_point_id") or str(uuid.uuid4())
            # Drop the derived contextualized_text from the payload — it's a
            # (context + text) duplicate used only for indexing. The short
            # `context` prefix and verbatim `text` are kept for transparency
            # and citations respectively.
            payload = {
                k: v
                for k, v in chunk.items()
                if k not in ("embedding", "contextualized_text")
            }

            # Sparse (BM25) is built from the SAME contextualized text as the
            # dense vector, so both retrieval arms benefit from the situating
            # context.
            index_text = chunk.get("contextualized_text") or chunk.get("text", "")
            vector: Any = chunk["embedding"]
            if use_sparse:
                indices, values = encode_document(index_text)
                if indices:
                    vector = {
                        DENSE_VECTOR_NAME: chunk["embedding"],
                        SPARSE_VECTOR_NAME: SparseVector(
                            indices=indices, values=values
                        ),
                    }

            points.append(PointStruct(id=point_id, vector=vector, payload=payload))
        return points

    async def sparse_search(
        self, collection_name: str, indices: list[int], values: list[float], limit: int
    ) -> list[dict[str, Any]]:
        """Native Qdrant sparse (BM25-style) search over the named sparse vector."""
        response = await self.client.query_points(
            collection_name=collection_name,
            query=SparseVector(indices=indices, values=values),
            using=SPARSE_VECTOR_NAME,
            limit=limit,
            with_payload=True,
        )
        return [
            {"id": point.id, "score": point.score, "payload": point.payload}
            for point in response.points
        ]

    async def retrieve_points(
        self, collection_name: str, point_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Fetch specific points (with payloads) by ID — used by graph expansion."""
        if not point_ids:
            return []
        records = await self.client.retrieve(
            collection_name=collection_name,
            ids=point_ids,
            with_payload=True,
        )
        return [{"id": rec.id, "payload": rec.payload} for rec in records]

    async def delete_by_document(
        self, tenant_id: str, collection_id: str, document_id: str
    ) -> None:
        """Deletes all chunks belonging to a specific document."""
        col_name = self._collection_name(tenant_id, collection_id)
        try:
            if await self.client.collection_exists(col_name):
                # We use the payload index to delete
                from qdrant_client.http import models

                await self.client.delete(
                    collection_name=col_name,
                    points_selector=models.FilterSelector(
                        filter=models.Filter(
                            must=[
                                models.FieldCondition(
                                    key="document_id",
                                    match=models.MatchValue(value=str(document_id)),
                                )
                            ]
                        )
                    ),
                )
                logger.info(
                    "Deleted document chunks from Qdrant", document_id=document_id
                )
        except Exception as e:
            logger.error("Failed to delete document from Qdrant", error=str(e))
            raise

    # ─── Visual / page-image companion collection ──────────────────────────
    #
    # These methods are complete and tested but intentionally NOT called from
    # anywhere yet: wiring page-image indexing into
    # `app/workers/ingestion_tasks.py` is a separate change (see the module
    # docstring of `app/rag/visual.py` for the exact call site sketch).

    def _visual_collection_name(self, tenant_id: str, collection_id: str) -> str:
        """Companion collection name for page-image vectors."""
        return (
            self._collection_name(tenant_id, collection_id) + VISUAL_COLLECTION_SUFFIX
        )

    @staticmethod
    def supports_multivector() -> bool:
        """
        Whether the installed qdrant-client exposes MAX_SIM multivector
        collections. ColPali is a late-interaction model, so multivector is the
        faithful representation; when the client is too old we degrade to a
        single mean-pooled vector per page (still useful, just coarser).
        """
        try:
            from qdrant_client.models import (  # noqa: F401
                MultiVectorComparator,
                MultiVectorConfig,
            )
        except ImportError:
            return False
        return "multivector_config" in getattr(VectorParams, "model_fields", {})

    @staticmethod
    def _is_multivector(embedding: Any) -> bool:
        """True for [[...], [...]] (per-patch), False for a flat [...]."""
        return bool(embedding) and isinstance(embedding[0], (list, tuple))

    async def ensure_page_collection(
        self, tenant_id: str, collection_id: str, vector_size: int
    ) -> str:
        """
        Create the companion page-image collection if absent; returns its name.

        Uses Qdrant multivector (MAX_SIM) config when the client supports it so
        ColPali's per-patch vectors are scored with late interaction; otherwise
        a plain cosine collection over mean-pooled page vectors.
        """
        col_name = self._visual_collection_name(tenant_id, collection_id)
        try:
            if await self.client.collection_exists(col_name):
                return col_name

            multivector_config = None
            if self.supports_multivector():
                from qdrant_client.models import (
                    MultiVectorComparator,
                    MultiVectorConfig,
                )

                multivector_config = MultiVectorConfig(
                    comparator=MultiVectorComparator.MAX_SIM
                )

            vector_params = VectorParams(
                size=vector_size,
                distance=Distance.COSINE,
                multivector_config=multivector_config,
            )
            await self.client.create_collection(
                collection_name=col_name, vectors_config=vector_params
            )
            await self.client.create_payload_index(
                collection_name=col_name,
                field_name="document_id",
                field_schema=PayloadSchemaType.KEYWORD,
            )
            logger.info(
                "Created Qdrant page-image collection",
                collection_name=col_name,
                multivector=multivector_config is not None,
                vector_size=vector_size,
            )
        except Exception as e:
            logger.error("Failed to ensure page-image collection", error=str(e))
            raise
        return col_name

    async def upsert_page_vectors(
        self, tenant_id: str, collection_id: str, pages: list[dict[str, Any]]
    ) -> None:
        """
        Index rendered page images.

        Each entry needs an `embedding` — either ColPali's per-patch
        multi-vector ``[[float, ...], ...]`` or a single pooled ``[float, ...]``
        — plus payload fields (`document_id`, `page_number`, ...). If the
        installed qdrant-client can't do multivector collections, multi-vectors
        are mean-pooled down to one vector per page before upserting.
        """
        if not pages:
            return

        multivector = self.supports_multivector()
        first = pages[0]["embedding"]
        if not first:
            logger.warning("Skipping page upsert — empty embedding")
            return
        vector_size = len(first[0]) if self._is_multivector(first) else len(first)

        col_name = await self.ensure_page_collection(
            tenant_id, collection_id, vector_size
        )

        points: list[PointStruct] = []
        for page in pages:
            embedding = page["embedding"]
            if not embedding:
                continue
            vector: Any = embedding
            if self._is_multivector(embedding) and not multivector:
                from app.rag.visual import mean_pool

                vector = mean_pool([list(v) for v in embedding])
            elif not self._is_multivector(embedding) and multivector:
                # A multivector collection always expects a list of vectors.
                vector = [embedding]

            payload = {k: v for k, v in page.items() if k != "embedding"}
            payload.setdefault("modality", "visual")
            points.append(
                PointStruct(
                    id=page.get("qdrant_point_id") or str(uuid.uuid4()),
                    vector=vector,
                    payload=payload,
                )
            )

        if not points:
            return

        await self.client.upsert(collection_name=col_name, points=points)
        logger.info(
            "Upserted page vectors to Qdrant",
            count=len(points),
            collection_name=col_name,
            multivector=multivector,
        )

    async def search_page_vectors(
        self,
        tenant_id: str,
        collection_id: str,
        query_vector: list[Any],
        limit: int = 20,
        document_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Search the page-image collection. `query_vector` may be ColPali's
        per-token multi-vector or a single pooled vector; it is coerced to
        whatever the collection was created with.

        Returns [] when the companion collection doesn't exist yet (a tenant
        that has never had visual indexing run), so callers can fuse visual
        hits opportunistically without special-casing.
        """
        if not query_vector:
            return []

        col_name = self._visual_collection_name(tenant_id, collection_id)
        if not await self.client.collection_exists(col_name):
            logger.info(
                "No page-image collection for this collection — skipping visual search",
                collection_name=col_name,
            )
            return []

        query: Any = query_vector
        if self._is_multivector(query_vector) and not self.supports_multivector():
            from app.rag.visual import mean_pool

            query = mean_pool([list(v) for v in query_vector])

        query_filter = None
        if document_id:
            from qdrant_client.http import models

            query_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="document_id",
                        match=models.MatchValue(value=str(document_id)),
                    )
                ]
            )

        response = await self.client.query_points(
            collection_name=col_name,
            query=query,
            limit=limit,
            with_payload=True,
            query_filter=query_filter,
        )
        return [
            {"id": point.id, "score": point.score, "payload": point.payload}
            for point in response.points
        ]

    async def delete_pages_by_document(
        self, tenant_id: str, collection_id: str, document_id: str
    ) -> None:
        """Remove a document's page vectors from the companion collection."""
        col_name = self._visual_collection_name(tenant_id, collection_id)
        try:
            if not await self.client.collection_exists(col_name):
                return
            from qdrant_client.http import models

            await self.client.delete(
                collection_name=col_name,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[
                            models.FieldCondition(
                                key="document_id",
                                match=models.MatchValue(value=str(document_id)),
                            )
                        ]
                    )
                ),
            )
            logger.info("Deleted document page vectors", document_id=document_id)
        except Exception as e:
            logger.error("Failed to delete page vectors from Qdrant", error=str(e))
            raise


vector_store = VectorStoreService()
