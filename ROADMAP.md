# 🗺️ Roadmap — Enterprise RAG AI Platform

> This document outlines the planned features and milestones for the platform. Items marked ✅ are complete, 🚧 are in progress, and 📋 are planned.

---

## ✅ v0.1.0 — Foundation (Current)

- [x] Multi-tenant FastAPI backend with RBAC
- [x] JWT + TOTP MFA authentication
- [x] SAML 2.0 / OIDC SSO integration
- [x] Dense vector retrieval via Qdrant
- [x] Document ingestion pipeline (Celery + Unstructured)
- [x] SSE streaming chat with citation
- [x] Next.js frontend (dark mode, glassmorphism, WAI-ARIA)
- [x] Full observability stack (OpenTelemetry + Prometheus + Grafana + Loki)
- [x] Helm charts for Kubernetes deployment
- [x] CI/CD with Trivy, Bandit, Mypy, ESLint
- [x] Python + TypeScript SDK scaffolding
- [x] BM25 Sparse Retrieval (Full Reciprocal Rank Fusion merge)

---

## ✅ v0.2.0 — Hybrid Retrieval & Accuracy
- [x] **Query Rewriting** — RAG-Fusion multi-query expansion (`app/rag/query_understanding.py`)
- [x] **Cross-Encoder Reranking** — `sentence-transformers` CrossEncoder (`app/rag/reranking.py`)
- [x] **Citation Highlighting** — The backend's sentence-level groundedness verdicts (`app/rag/citation.py`) now reach the chat UI: each reply shows a groundedness badge and lists any sentences the citation matcher couldn't support against the retrieved chunks (`frontend/src/components/chat/ChatPanel.tsx`). Scoped as a flagged-sentence list rather than inline character-offset highlighting inside the rendered markdown, which would be fragile against markdown reformatting (bold/lists/tables shifting sentence boundaries).
- [x] **RAG Evaluation Dashboard** — hit_rate/MRR/nDCG/precision/recall/faithfulness are computed for real and persisted per run (`app/api/v1/evaluation.py`, `app/rag/evaluation_store.py`, `app/rag/faithfulness.py`); previously returned hardcoded numbers
- [x] **Conversation Memory** — messages that age out of the context window are summarized (one LLM call) into `Conversation.summary` instead of being dropped, and re-injected on every turn (`app/rag/conversation_memory.py`)
- [x] **Table/Chart Parsing** — Tables: Unstructured runs with `infer_table_structure=True`; `Table`/`TableChunk` elements keep their row/column HTML (`table_html`), which flows through chunking into the LLM's context (`app/rag/context_builder.py`). XLSX is parsed per sheet (the `unstructured[xlsx]` extra is declared in `pyproject.toml`). Charts: embedded chart/figure images are described by a vision-capable LLM at ingestion time (`app/rag/chart_vision.py`, opt-in via `RAG_CHART_VISION_ENABLED` — off by default, needs a vision-capable model behind the LiteLLM proxy) and the description is indexed like any other text. Honest scope: this is a prose *description* of what the model can see (chart type, axis labels, legend, overall trend), not a chart-to-data extractor — numeric series are not reliably recovered.

---

## 🚧 v0.3.0 — Enterprise Controls

- [x] **Row-Level Security (RLS)** — PostgreSQL-native, fail-closed with `FORCE ROW LEVEL SECURITY` on every tenant-scoped table (`alembic/versions/002_graph_rag_tables.py`, `003_postgresql_rls.py`)
- [x] **Prompt Guardrails** — Two layers: heuristic regex (zero-latency, always runs) plus a secondary LLM classification pass for borderline messages (soft signal words with no hard regex match), fail-open on model/proxy error (`app/security/prompt_guard.py`, `PROMPT_GUARD_LLM_ENABLED`). Tenants can add their own block rules via `PATCH /admin/settings` → `prompt_guard_rules` (pattern + reason), managed from the admin UI (`/admin/security`).
- [x] **Data Retention Policies** — Daily Celery Beat job purges messages and audit logs past their retention window, tenant by tenant (`app/compliance/data_retention.py`). Message retention defaults to `DATA_RETENTION_MESSAGE_DAYS` (730) but is per-tenant configurable via `PATCH /admin/settings` → `data_retention.message_retention_days`; audit-log retention (`DATA_RETENTION_AUDIT_LOG_DAYS`, 1825) is global by design (compliance record, not tenant-scoped by RLS).
- [x] **Compliance Export** — `GET /compliance/my-data` (GDPR portability), `POST /compliance/delete-my-data` (right to be forgotten), `GET /compliance/audit-export` (signed ZIP of the tenant's audit log, admin-only) — `app/compliance/`
- [x] **Webhook System** — `document.ingested`, `document.failed`, and `chat.completed` events are dispatched to registered webhooks in real time (`app/services/webhook_dispatcher.py`, wired from `app/workers/ingestion_tasks.py` and `app/api/v1/chat.py`)
- [x] **Billing Dashboard** — Stripe-backed plan/portal endpoints and per-tenant token quota enforcement (`app/api/v1/billing.py`, `app/services/quota_manager.py`)
- [x] **Slack / Teams Integration** — Slack Q&A via the agentic loop (`app/api/v1/integrations/slack.py`); no Teams integration yet
- [x] **SSO self-service** — Tenant admins configure OIDC (Azure AD, Google) and SAML from the admin UI (`/admin/sso`) instead of raw API calls

---

## 🚧 v0.4.0 — Advanced AI

- [x] 🚧 **Agentic Workflows** — Opt-in ReAct loop in the main chat (`agent_mode: true` on `POST /conversations/{id}/messages`), not just Slack. Two tools registered: calculator and an on-demand knowledge-base search (`app/tools/base.py`, `app/llm/agent.py`). Still limited compared to a general tool-use platform — no arbitrary internal-API tools yet.
- [x] **Tool Use / Function Calling** — see Agentic Workflows above; the framework (tool registration, per-request scoped tools, ReAct loop) is real and extensible
- [x] **Knowledge Graph** — Postgres-backed entity co-occurrence graph (`app/rag/graph.py`), reachable from the main CRAG pipeline for relational ("why/how/compare") queries
- [ ] **Fine-tuning Pipeline** — Not started
- [x] **Federated Search** — A single query can span multiple collections (`collection_ids` on `POST /conversations/{id}/messages`, `HybridRetriever.retrieve_multi`)
- [x] 🚧 **Vision RAG** — The ColPali embedder, a companion Qdrant page-image collection, RRF fusion of visual hits, and ingestion/deletion wiring are all implemented (`app/rag/visual.py`, `app/rag/vector_store.py`, `app/rag/retrieval.py`, `app/workers/ingestion_tasks.py`, `app/api/v1/documents.py`) behind `RAG_MULTIMODAL_ENABLED` (off by default). **Still missing:** never run against real GPU hardware/a real ColPali checkpoint — only exercised with mocked torch/colpali-engine in CI. Chart/diagram data-series understanding (as opposed to page-appearance retrieval) is a separate, unimplemented capability.

---

## 📋 v1.0.0 — GA Release (Q2 2027)

- [ ] **One-click installer** — Automated `install.sh` with Docker/K8s auto-detection
- [ ] **Web UI installer wizard** — Browser-based setup with model selection and tenant creation
- [ ] **Air-gap bundle** — Complete offline package with all models included
- [ ] **SOC 2 Type II compliance** — Security audit and certification
- [ ] **Paid support tiers** — Community, Professional, Enterprise

---

## 💬 How to Influence the Roadmap

- Open a [GitHub Discussion](https://github.com/ardamoustafa1/OpenRAG/discussions) with your use case
- Upvote [existing feature requests](https://github.com/ardamoustafa1/OpenRAG/issues?q=is%3Aissue+label%3Afeature-request)
- Comment on any roadmap item — your vote counts!

---

> **Note:** Timelines are aspirational. The core team prioritizes based on community feedback, security requirements, and enterprise partner needs.
