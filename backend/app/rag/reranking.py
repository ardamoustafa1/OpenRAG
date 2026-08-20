import asyncio
import threading
from typing import Any, Dict, List

import structlog

from app.core.config import settings

try:
    from sentence_transformers import CrossEncoder
except ImportError:
    CrossEncoder = None

logger = structlog.get_logger()


class RerankerService:
    """
    Cross-Encoder Re-Ranking using sentence-transformers.
    Evaluates the relevance of each retrieved chunk against the query.

    The model is loaded lazily on first use (keeps app startup and test runs
    fast) and inference is offloaded to a worker thread via `arerank` so the
    CPU/GPU-bound forward pass never blocks the event loop.
    """

    def __init__(
        self,
        model_name: str | None = None,
        min_score: float | None = None,
    ):
        self.model_name = model_name or settings.RERANKER_MODEL
        self.min_score = (
            min_score if min_score is not None else settings.RERANKER_MIN_SCORE
        )
        self.model: Any = None
        self._load_attempted = False
        self._load_lock = threading.Lock()

    def _ensure_model(self) -> None:
        """Load the cross-encoder once, on first use, thread-safely."""
        if self._load_attempted:
            return
        with self._load_lock:
            if self._load_attempted:
                return
            self._load_attempted = True
            if CrossEncoder is None:
                logger.warning(
                    "sentence-transformers not installed. Reranking will be disabled."
                )
                return
            try:
                logger.info(
                    "Loading Cross-Encoder model...", model_name=self.model_name
                )
                # Loads to GPU if available, else CPU
                self.model = CrossEncoder(self.model_name, max_length=512)
            except Exception as e:
                logger.error("Failed to load Cross-Encoder model", error=str(e))

    async def arerank(
        self, query: str, retrieved_chunks: List[Dict[str, Any]], top_k: int = 10
    ) -> List[Dict[str, Any]]:
        """Async reranking — runs the blocking forward pass in a worker thread."""
        if not retrieved_chunks:
            return []
        return await asyncio.to_thread(self.rerank, query, retrieved_chunks, top_k)

    def rerank(
        self, query: str, retrieved_chunks: List[Dict[str, Any]], top_k: int = 10
    ) -> List[Dict[str, Any]]:
        """
        Reranks the retrieved chunks and filters out those below min_score.
        """
        self._ensure_model()
        if not self.model or not retrieved_chunks:
            # If no model is loaded, just return the top_k from the RRF list
            return retrieved_chunks[:top_k]

        try:
            # Prepare pairs: (query, document_text)
            pairs = [
                [query, chunk["payload"].get("text", "")] for chunk in retrieved_chunks
            ]

            # Predict scores in batch
            scores = self.model.predict(pairs, batch_size=32)

            # Combine scores with chunks
            scored_chunks = []
            for i, score in enumerate(scores):
                # Convert numpy float32 to python float
                float_score = float(score)
                if float_score >= self.min_score:
                    chunk = retrieved_chunks[i].copy()
                    chunk["rerank_score"] = float_score
                    scored_chunks.append(chunk)

            # Sort descending by cross-encoder score
            scored_chunks.sort(key=lambda x: x["rerank_score"], reverse=True)

            return scored_chunks[:top_k]

        except Exception as e:
            logger.error("Reranking failed", error=str(e))
            # Fallback to RRF ordering
            return retrieved_chunks[:top_k]


reranker = RerankerService()
