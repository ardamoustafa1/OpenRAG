# OpenRAG — Enterprise RAG Platform Architecture Report

## Executive Summary

OpenRAG is an enterprise-grade, 100% on-premise Retrieval-Augmented Generation (RAG) platform engineered for organizations with rigorous data privacy and compliance requirements.

## Core System Architecture

1. **API Layer (FastAPI):** High-performance Python async backend providing REST and Server-Sent Events (SSE) streaming endpoints. Integrated with JWT + TOTP MFA, SAML 2.0 / OIDC SSO, and RBAC.
2. **Hybrid Retrieval (Qdrant + BM25):** Dense vector search via Qdrant combined with sparse BM25 retrieval, fused using Reciprocal Rank Fusion (RRF) and Cross-Encoder Re-ranking.
3. **Asynchronous Ingestion Pipeline (Celery + Redis + MinIO):** Document parsing via Unstructured, chunking, PII detection/masking, and vector embedding generation.
4. **Relational & Vector Storage:** PostgreSQL (Metadata, Auth, RLS Policies) and Qdrant (Vector embeddings).
5. **Observability Stack:** OpenTelemetry tracing, Prometheus metrics, Grafana dashboards, Loki log aggregation, and Langfuse LLM tracing.
6. **Frontend UI (Next.js):** Modern React dashboard supporting real-time SSE chat, document management, and admin controls (Evaluation, Webhooks, Billing).

## Security & Compliance

- **PostgreSQL Native Row-Level Security (RLS):** Logical isolation of multi-tenant document collections.
- **Outbound Webhook Dispatcher:** Real-time event notifications for document ingestion and chat completions.
- **PII Guardrails & Secrets Management:** Automated redaction of sensitive identifiers prior to LLM inference.
