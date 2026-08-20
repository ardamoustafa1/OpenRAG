# Multimodal / Visual Retrieval (ColPali)

OpenRAG's default pipeline indexes the *text* extracted from documents. For
documents where meaning lives in the layout — engineering drawings, financial
statements, charts, scanned forms, handwriting — OCR loses that signal.
Visual retrieval indexes the **rendered page image** instead, using a local,
open-source vision model (ColPali), so pages are retrievable by appearance.

This is **opt-in and off by default**, because the vision model pulls in heavy
dependencies (PyTorch) that most text-only deployments don't need.

## Status

**Implemented** (the reference forward pass that used to live in this document
is now real code):

`backend/app/rag/visual.py`

- `VisualEmbedder` — the interface the pipeline binds to
  (`embed_pages`, `embed_pages_multivector`, `embed_query`).
- `NoOpVisualEmbedder` — the default (visual retrieval disabled, zero cost).
- `ColPaliVisualEmbedder` — local ColPali with the real forward pass: PIL
  decode → `processor.process_images` → device transfer → `torch.no_grad()`
  model call → per-patch multi-vector. Still lazy-loaded, so torch is never
  imported unless the feature is on. `embed_query` uses ColPali's text tower
  (`processor.process_queries`) so queries land in the same space.
- `mean_pool()` — collapses a multi-vector to one vector, for stores without
  MAX_SIM support.
- `render_pdf_pages()` — renders PDF pages to PNGs via PyMuPDF.

`backend/app/rag/vector_store.py`

- A **companion collection** per text collection, named
  `{text_collection}_visual`, holding page-level points.
- `ensure_page_collection()` creates it with Qdrant's
  `MultiVectorConfig(comparator=MAX_SIM)` when the installed `qdrant-client`
  supports it (checked at runtime by `supports_multivector()`); otherwise it
  falls back to a plain cosine collection over **mean-pooled** page vectors.
  The same fallback is applied to both indexed vectors and query vectors, so
  the two paths stay consistent.
- `upsert_page_vectors()`, `search_page_vectors()`,
  `delete_pages_by_document()`. Page payloads carry `document_id`,
  `page_number`, and `modality: "visual"`.

`backend/app/rag/retrieval.py`

- When `RAG_MULTIMODAL_ENABLED` is on, `HybridRetriever.retrieve()` adds a
  third arm (`_visual_search`) to the same `asyncio.gather` as dense and
  sparse, and feeds it into `_reciprocal_rank_fusion` with weight
  `DEFAULT_VISUAL_WEIGHT` (0.5, overridable via a future `RAG_VISUAL_WEIGHT`
  setting). Visual failures are logged and skipped, never fatal.
- With the flag **off** (the default) nothing changes: the visual module is not
  even imported, and no extra task is scheduled.

### Ingestion wiring

Page images **are indexed automatically** when `RAG_MULTIMODAL_ENABLED=true`:
`_process_document_async` in `app/workers/ingestion_tasks.py` renders PDF
pages, embeds them, and upserts into the companion collection as part of the
normal ingestion pipeline (a failure there is logged and skipped, never fails
the document). `delete_document` in `app/api/v1/documents.py` calls
`delete_pages_by_document()` alongside `delete_by_document()` so page vectors
don't outlive the document.

Note: the tensor path has only been exercised against mocked
torch/colpali-engine in CI — it has not been run on real GPU hardware.

## Enabling

1. Install the optional dependencies:

   ```bash
   pip install ".[multimodal]"
   ```

2. Turn the feature on:

   ```bash
   RAG_MULTIMODAL_ENABLED=true
   ```

3. Wire page indexing into ingestion (see "Not yet wired" above) and re-ingest
   the documents you want retrievable by appearance.

At query time nothing else is needed: the query is embedded with ColPali's
text tower and visual hits are fused into the existing RRF step in
`app/rag/retrieval.py`.

## Why local-first

ColPali is open-source and runs on your own GPU, keeping the on-prem guarantee
intact. Teams that prefer a hosted vision model can instead point
`VisualEmbedder` at any provider by implementing the same interface — the rest
of the pipeline is unaffected.
