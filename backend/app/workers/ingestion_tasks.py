import asyncio
import json
import uuid
from typing import Any

import structlog
from asgiref.sync import async_to_sync
from rank_bm25 import BM25Okapi
from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import settings
from app.core.db import tenant_session
from app.models.document import Document, DocumentChunk
from app.models.log import AuditLog
from app.models.tenant import Tenant
from app.models.types import RedisClient
from app.rag.bm25_serializer import BM25Serializer
from app.rag.chunking import chunking_service
from app.rag.contextual import contextual_enricher
from app.rag.embedding import embedding_service
from app.rag.extraction import extraction_service
from app.rag.graph import graph_service
from app.rag.semantic_cache import SemanticCache
from app.rag.tokenization import tokenize
from app.rag.vector_store import vector_store
from app.rag.visual import render_pdf_pages, visual_embedder
from app.security.pii_detector import pii_detector
from app.services.storage import storage_service
from app.services.webhook_dispatcher import webhook_dispatcher
from app.workers.celery_app import celery_app

logger = structlog.get_logger()


async def _redact_pii_in_chunks(
    db: Any, chunks: list[dict[str, Any]], tenant_id: str, document_id: str
) -> list[dict[str, Any]]:
    """
    Redact PII from chunk text per the tenant's configured policy, and record
    an audit trail of how many instances (by type) were redacted. Runs before
    embedding so raw PII never reaches the vector store, BM25 index, or LLM
    context window.
    """
    if not settings.PII_REDACTION_ENABLED:
        return chunks

    tenant = await db.get(Tenant, tenant_id)
    mode = (
        (tenant.settings or {}).get("pii_redaction_mode", settings.PII_DEFAULT_MODE)
        if tenant
        else settings.PII_DEFAULT_MODE
    )
    if mode == "off":
        return chunks

    counts_by_type: dict[str, int] = {}
    total = 0
    for chunk in chunks:
        redacted_text, matches = pii_detector.redact(chunk["text"], mode=mode)
        if matches:
            chunk["text"] = redacted_text
            chunk["pii_redacted"] = True
            for match in matches:
                counts_by_type[match.type.value] = (
                    counts_by_type.get(match.type.value, 0) + 1
                )
                total += 1

    if total:
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                action="pii_redacted",
                resource_type="document",
                resource_id=document_id,
                new_value={"mode": mode, "total": total, "by_type": counts_by_type},
            )
        )
        await db.commit()
        logger.info(
            "PII redacted during ingestion",
            document_id=document_id,
            total=total,
            by_type=counts_by_type,
        )

    return chunks


async def emit_progress(
    redis: RedisClient, document_id: str, stage: str, progress: float, message: str
) -> None:
    """Publish progress to a Redis channel specific to the document."""
    channel = f"doc_progress:{document_id}"
    payload = {
        "document_id": document_id,
        "stage": stage,
        "progress": progress,
        "message": message,
    }
    await redis.publish(channel, json.dumps(payload))
    logger.info(
        "Progress updated", document_id=document_id, stage=stage, progress=progress
    )


async def _process_document_async(
    document_id: str,
    tenant_id: str,
    collection_id: str,
    object_name: str,
    filename: str,
    content_type: str,
) -> None:
    redis = Redis.from_url(settings.REDIS_URL)

    # RLS is fail-closed: a worker session must declare the tenant it is
    # processing for, or every documents/document_chunks query returns empty.
    async with tenant_session(tenant_id) as db:
        try:
            await emit_progress(
                redis, document_id, "extraction", 0.1, "Downloading document..."
            )

            # Step 1: Download from MinIO
            file_bytes = storage_service.download_file(object_name)

            # Step 2 & 3 & 4: Extract and clean
            await emit_progress(
                redis, document_id, "extraction", 0.3, "Extracting text and metadata..."
            )
            extraction_result = extraction_service.process_file(
                file_bytes, filename, content_type, tenant_id=tenant_id
            )
            elements = extraction_result["elements"]

            # Step 5: Semantic Chunking
            await emit_progress(
                redis, document_id, "chunking", 0.5, "Chunking document structurally..."
            )
            chunks = chunking_service.chunk_elements(elements, document_id=document_id)
            total_tokens = sum(c["token_count"] for c in chunks)

            # Step 5b: PII Redaction (before embedding — raw PII must never
            # reach the vector store, BM25 index, or an LLM context window)
            await emit_progress(
                redis, document_id, "pii_scan", 0.6, "Scanning for sensitive data..."
            )
            chunks = await _redact_pii_in_chunks(db, chunks, tenant_id, document_id)

            # Assign stable Qdrant point IDs now, so the knowledge graph and the
            # vector upsert reference the SAME chunk identity.
            for chunk in chunks:
                chunk["qdrant_point_id"] = str(uuid.uuid4())

            # Step 5c: Contextual Retrieval — situate each (already PII-redacted)
            # chunk within its document so the situating context is PII-free too
            await emit_progress(
                redis, document_id, "contextualizing", 0.65, "Adding chunk context..."
            )
            chunks = await contextual_enricher.enrich_chunks(chunks, tenant_id)

            # Step 5d: GraphRAG — extract entities/relations for graph expansion
            await emit_progress(
                redis, document_id, "graph", 0.68, "Extracting knowledge graph..."
            )
            await graph_service.extract_and_store(
                db, chunks, tenant_id, collection_id, document_id
            )

            # Step 6: Embedding
            await emit_progress(
                redis, document_id, "embedding", 0.7, "Generating vector embeddings..."
            )
            embedded_chunks = await embedding_service.embed_chunks(
                chunks, tenant_id=tenant_id
            )

            # Step 7: Qdrant Upsert
            await emit_progress(
                redis, document_id, "indexing", 0.9, "Indexing vectors to Qdrant..."
            )
            await vector_store.upsert_chunks(tenant_id, collection_id, embedded_chunks)

            # Step 7b: Visual (ColPali) page indexing — opt-in, PDF-only. Off
            # by default (RAG_MULTIMODAL_ENABLED=false), and never blocks
            # ingestion: a visual-indexing failure is logged and skipped
            # rather than failing the whole document.
            if settings.RAG_MULTIMODAL_ENABLED and visual_embedder.is_available:
                try:
                    await emit_progress(
                        redis, document_id, "visual_indexing", 0.92,
                        "Indexing page images...",
                    )
                    page_images = await asyncio.to_thread(render_pdf_pages, file_bytes)
                    if page_images:
                        vectors = await asyncio.to_thread(
                            visual_embedder.embed_pages_multivector, page_images
                        )
                        await vector_store.upsert_page_vectors(
                            tenant_id,
                            collection_id,
                            [
                                {
                                    "embedding": vec,
                                    "document_id": str(document_id),
                                    "page_number": i + 1,
                                    "filename": filename,
                                }
                                for i, vec in enumerate(vectors)
                            ],
                        )
                        logger.info(
                            "Visual page indexing complete",
                            document_id=document_id,
                            pages=len(page_images),
                        )
                except Exception as e:
                    logger.warning(
                        "Visual page indexing failed — continuing without it",
                        document_id=document_id,
                        error=str(e),
                    )

            # Step 8: Update PostgreSQL Status
            doc = await db.get(Document, document_id)
            if doc:
                doc.status = "ready"
                doc.token_count = total_tokens
                doc.chunk_count = len(chunks)
                await db.commit()

            await emit_progress(
                redis, document_id, "completed", 1.0, "Document processed successfully."
            )
            logger.info(
                "Document processing completed successfully", document_id=document_id
            )

            # Step 9: Trigger BM25 index rebuild for the collection
            build_bm25_index.delay(tenant_id, collection_id)

            await webhook_dispatcher.dispatch_event(
                tenant_id,
                "document.ingested",
                {
                    "document_id": document_id,
                    "collection_id": collection_id,
                    "chunk_count": len(chunks),
                    "token_count": total_tokens,
                },
            )

        except Exception as e:
            logger.error(
                "Document processing failed", document_id=document_id, error=str(e)
            )
            # Update DB with error
            doc = await db.get(Document, document_id)
            if doc:
                doc.status = "failed"
                doc.error_message = str(e)
                await db.commit()

            await emit_progress(redis, document_id, "failed", 0.0, f"Error: {str(e)}")
            await webhook_dispatcher.dispatch_event(
                tenant_id,
                "document.failed",
                {"document_id": document_id, "collection_id": collection_id, "error": str(e)},
            )
            raise e
        finally:
            await redis.close()


@celery_app.task(bind=True, max_retries=3, retry_backoff=True)  # type: ignore[untyped-decorator]
def process_document(
    self: Any,
    document_id: str,
    tenant_id: str,
    collection_id: str,
    object_name: str,
    filename: str,
    content_type: str,
) -> None:
    """
    Synchronous Celery task wrapper that runs the async pipeline.
    """
    logger.info("Celery task started: process_document", document_id=document_id)
    try:
        async_to_sync(_process_document_async)(
            document_id, tenant_id, collection_id, object_name, filename, content_type
        )
    except Exception as exc:
        logger.error(
            "Task failed, scheduling retry", document_id=document_id, error=str(exc)
        )
        raise self.retry(exc=exc) from exc


async def _build_bm25_index_async(tenant_id: str, collection_id: str) -> None:
    """Fetches all chunks for a collection, builds BM25, and caches in Redis."""
    redis: RedisClient = Redis.from_url(settings.REDIS_URL)

    async with tenant_session(tenant_id) as db:
        try:
            # Fetch all chunks for this collection via a join
            stmt = (
                select(DocumentChunk)
                .join(Document)
                .where(Document.collection_id == collection_id)
            )
            result = await db.execute(stmt)
            chunks = result.scalars().all()

            if not chunks:
                return

            # Tokenize content with the shared BM25 tokenizer (must match query side)
            corpus = [tokenize(chunk.content) for chunk in chunks]

            # Build BM25
            bm25 = BM25Okapi(corpus)

            # Create mapping for retrieval
            mapping = [
                {"id": str(chunk.qdrant_point_id), "payload": chunk.metadata_}
                for chunk in chunks
            ]

            # Cache payload using safe JSON serialization
            json_payload = BM25Serializer.to_json(bm25, mapping)

            col_name = f"tenant_{str(tenant_id).replace('-', '')}_col_{str(collection_id).replace('-', '')}"
            await redis.set(f"bm25:{col_name}", json_payload)

            # Collection content changed — cached retrieval results are stale
            await SemanticCache(redis).invalidate(col_name)

            logger.info(
                "BM25 index built and cached successfully",
                collection_id=collection_id,
                chunks=len(chunks),
            )

        except Exception as e:
            logger.error(
                "BM25 index build failed", error=str(e), collection_id=collection_id
            )
        finally:
            await redis.close()


@celery_app.task(bind=True)  # type: ignore[untyped-decorator]
def build_bm25_index(self: Any, tenant_id: str, collection_id: str) -> None:
    """Synchronous Celery task wrapper to build BM25 index."""
    logger.info("Celery task started: build_bm25_index", collection_id=collection_id)
    try:
        async_to_sync(_build_bm25_index_async)(tenant_id, collection_id)
    except Exception as exc:
        logger.error("BM25 build task failed", error=str(exc))
        raise self.retry(exc=exc) from exc
