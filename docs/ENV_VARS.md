# Environment Variables Reference

This document explains every environment variable read by the backend (see
`backend/app/core/config.py`, the single source of truth — this table is
generated from it and should be regenerated whenever that file changes).
`.env.example` has copy-pasteable defaults and `openssl rand` snippets for
every secret below.

## Core Settings

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `ENVIRONMENT` | `development` \| `staging` \| `production`. In production, Swagger docs are disabled and `ALGORITHM=HS256` is rejected at startup. | `development` | Yes |
| `API_V1_STR` | API v1 route prefix. | `/api/v1` | No |
| `LOG_LEVEL` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL`. | `INFO` | No |
| `CORS_ALLOW_ORIGINS` | JSON array of allowed CORS origins. | `[]` | Yes |
| `ALLOWED_HOSTS` | JSON array of allowed `Host` headers (TrustedHostMiddleware). | `["*"]` | Recommended in prod |
| `FRONTEND_URL` | Public frontend origin, used to build links in emails (e.g. password reset). | - | Yes |

## Infrastructure Connection Strings

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `DATABASE_URL` | Asyncpg connection string to PostgreSQL. | `postgresql+asyncpg://postgres:postgres@localhost:5432/rag_db` | Yes |
| `REDIS_URL` | Redis connection string (cache, queues, token blacklist, rate limiting). | `redis://localhost:6379/0` | Yes |
| `QDRANT_HOST` | Qdrant hostname (no scheme). | `localhost` | Yes |
| `QDRANT_PORT` | Qdrant HTTP port. | `6333` | No |
| `MINIO_ENDPOINT` | MinIO API endpoint (`host:port`, no scheme). | `localhost:9000` | Yes |
| `MINIO_SECURE` | Use HTTPS for MinIO. | `false` | No |

## Storage Credentials (MinIO)

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `MINIO_ACCESS_KEY` | Access key for MinIO. | `admin` | Yes (change in prod) |
| `MINIO_SECRET_KEY` | Secret key for MinIO. | `admin123` | **Yes — change in prod** |
| `MINIO_BUCKET_NAME` | Default bucket for document uploads. | `rag-documents` | No |

## LLM Integration

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `LITELLM_BASE_URL` | Endpoint for the LiteLLM proxy. | `http://litellm:4000` | Yes |
| `OLLAMA_BASE_URL` | Endpoint for local Ollama (model preloading, local fallback). | `http://ollama:11434` | No |
| `EMBEDDING_MODEL` | Model name (via LiteLLM) used for document/query embeddings. | `bge-m3` | No |
| `HYDE_MODEL` | Model used to generate HyDE hypothetical-answer embeddings. | `phi-4-mini` | No |
| `RERANKER_MODEL` | Cross-encoder model name for reranking. | `BAAI/bge-reranker-base` | No |
| `RERANKER_MIN_SCORE` | Minimum cross-encoder score to keep a chunk. | `-5.0` | No |

There is no `OPENAI_API_KEY` setting — all model routing goes through
`LITELLM_BASE_URL` / `OLLAMA_BASE_URL`. To route specific models to OpenAI (or
any paid provider), configure that provider inside the LiteLLM proxy
(`infra/litellm/config.yaml`), not via a backend env var.

## Authentication & Cryptography

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `SECRET_KEY` | Signs JWTs when `ALGORITHM=HS256`. 32+ random bytes. | - | **Yes** |
| `SECRET_KEY_PREVIOUS` | Previous `SECRET_KEY`, kept during rotation so already-issued tokens still verify. | - | No |
| `ALGORITHM` | JWT signing algorithm. `HS256` is **rejected** when `ENVIRONMENT=production`. | `HS256` | No |
| `JWT_PRIVATE_KEY` | RSA/EC private key (PEM) used to sign tokens when `ALGORITHM` is asymmetric (RS256/ES256/PS256). | - | Required in prod (with default `ALGORITHM`) |
| `JWT_PUBLIC_KEY` | Matching public key, used to verify tokens. | - | Required in prod |
| `JWT_PUBLIC_KEY_PREVIOUS` | Previous public key, kept during key rotation. | - | No |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime. | `30` | No |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token lifetime. | `7` | No |
| `ENCRYPTION_KEY` | Fernet key for at-rest field encryption (e.g. `User.mfa_secret`). **Must differ from `SECRET_KEY`** — the app refuses to start if they're equal. | - | **Yes** |
| `ENCRYPTION_KEY_PREVIOUS` | Previous `ENCRYPTION_KEY`, kept for zero-downtime rotation of encrypted columns. | - | No |

Generate `SECRET_KEY` / `ENCRYPTION_KEY` with `openssl rand -hex 32`. Generate
an RSA keypair for production with:
```bash
openssl genrsa -out jwt_private.pem 2048
openssl rsa -in jwt_private.pem -pubout -out jwt_public.pem
```

## Secrets Provider (Vault)

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `SECRETS_PROVIDER` | `env` (read secrets from env vars, default) or `vault` (fetch from HashiCorp Vault at startup). | `env` | No |
| `VAULT_ADDR` | Vault server address. | - | Required if `SECRETS_PROVIDER=vault` |
| `VAULT_TOKEN` | Vault auth token. | - | Required if `SECRETS_PROVIDER=vault` |
| `VAULT_NAMESPACE` | Vault Enterprise namespace. | - | No |
| `VAULT_KV_MOUNT` | KV v2 secrets engine mount point. | `secret` | No |
| `VAULT_SECRET_PATH` | Path within the mount holding this app's secrets. | `openrag/backend` | No |

See `infra/vault/README.md` — the bundled Vault container runs in dev mode
(fixed root token, auto-unseal) and is **not** suitable for production; point
`VAULT_ADDR` at a real Vault cluster instead.

## Email (SMTP)

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `SMTP_HOST` | SMTP server hostname. | `localhost` | Yes (for password reset / invites) |
| `SMTP_PORT` | SMTP server port. | `587` | No |
| `SMTP_USER` | SMTP auth username. | - | Depends on provider |
| `SMTP_PASSWORD` | SMTP auth password. | - | Depends on provider |
| `EMAIL_FROM_ADDRESS` | `From:` address on outbound email. | `noreply@openrag.local` | No |
| `EMAIL_FROM_NAME` | `From:` display name. | `OpenRAG` | No |

## Billing (Stripe)

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `STRIPE_API_KEY` | Stripe secret key. | - | No (billing routes disabled without it) |
| `STRIPE_WEBHOOK_SECRET` | Verifies Stripe webhook signatures. | - | No |

## Integrations

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `SLACK_SIGNING_SECRET` | Verifies inbound Slack request signatures. | - | Required to enable Slack integration |
| `SLACK_BOT_TOKEN` | Bot token used to post back to Slack. | - | Required to enable Slack integration |

## PII Detection & Redaction

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `PII_REDACTION_ENABLED` | Global kill switch for PII scanning at ingestion and in logs. | `true` | No |
| `PII_DEFAULT_MODE` | `off` \| `mask` \| `hash`. Default per-tenant redaction mode (overridable via `tenant.settings.pii_redaction_mode`). | `mask` | No |

## RAG Pipeline Tuning

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `RAG_DENSE_WEIGHT` | Weight of dense (vector) results in RRF fusion. | `0.6` | No |
| `RAG_SPARSE_WEIGHT` | Weight of sparse (BM25) results in RRF fusion. | `0.4` | No |
| `RAG_NATIVE_SPARSE_ENABLED` | Store BM25-style sparse vectors natively in Qdrant instead of the legacy Redis BM25 index. | `true` | No |
| `RAG_FRESHNESS_BOOST` | Multiplicative RRF score boost for documents newer than 30 days. | `1.2` | No |
| `RAG_MULTI_QUERY_ENABLED` | Enable RAG-Fusion query-paraphrase expansion. | `true` | No |
| `RAG_MULTI_QUERY_COUNT` | Number of paraphrased query variants to generate. | `2` | No |
| `RAG_SEMANTIC_CACHE_ENABLED` | Cache near-duplicate query results. | `true` | No |
| `RAG_SEMANTIC_CACHE_THRESHOLD` | Cosine-similarity threshold to count as a cache hit. | `0.97` | No |
| `RAG_SEMANTIC_CACHE_TTL_SECONDS` | Cache entry TTL. | `3600` | No |
| `RAG_CONTEXTUAL_ENABLED` | Anthropic-style contextual retrieval: prepend an LLM-generated situating sentence to each chunk. | `true` | No |
| `RAG_CONTEXTUAL_MODEL` | Model used to generate situating sentences. | `phi-4-mini` | No |
| `RAG_CONTEXTUAL_MAX_DOC_CHARS` | Max document length considered for contextual situating. | see config.py | No |
| `RAG_CONTEXTUAL_CONCURRENCY` | Max concurrent contextual-retrieval LLM calls during ingestion. | see config.py | No |
| `RAG_CRAG_ENABLED` | Corrective RAG: grade retrieval and retry/abstain on weak results. | `true` | No |
| `RAG_CRAG_MIN_SCORE` | Rerank score below which a query-rewrite retry is triggered. | see config.py | No |
| `RAG_CRAG_ABSTAIN_SCORE` | Rerank score below which the generator is told to abstain. | see config.py | No |
| `RAG_GRAPH_ENABLED` | GraphRAG: expand retrieval with entity-linked neighbor chunks for relational questions. | `true` | No |
| `RAG_GRAPH_MODEL` | Model used for entity extraction. | see config.py | No |
| `RAG_GRAPH_MAX_NEIGHBORS` | Max neighbor chunks pulled in per graph expansion. | see config.py | No |
| `RAG_MULTIMODAL_ENABLED` | Enable image/page-level visual embedding (ColPali). Off by default — see `docs/MULTIMODAL.md`. | `false` | No |

All model-name defaults above point at local, open-source models served
through the LiteLLM proxy → Ollama/vLLM. Switching to a paid provider is a
LiteLLM config change, not a code change.

## Observability

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `LANGFUSE_PUBLIC_KEY` | Langfuse project public key (LLM tracing). | - | No |
| `LANGFUSE_SECRET_KEY` | Langfuse project secret key. | - | No |
| `LANGFUSE_HOST` | Langfuse instance URL. | `http://langfuse:3000` | No |
| `OTLP_ENDPOINT` | OpenTelemetry Collector endpoint (traces/metrics export). | - | No |

The following are consumed directly by `docker-compose.yml` (not by the
backend `Settings` class), but are equally required to bring the stack up:
`GRAFANA_ADMIN_PASSWORD`, `LANGFUSE_NEXTAUTH_SECRET`, `LANGFUSE_SALT`,
`LANGFUSE_DB_PASSWORD`, `TRAEFIK_DASHBOARD_CREDENTIALS`, `FLOWER_BASIC_AUTH`,
`POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD`, `MINIO_ROOT_USER`,
`MINIO_ROOT_PASSWORD`, `INITIAL_ADMIN_PASSWORD`. `install.sh` generates
secure random values for all of these automatically — see `.env.example` for
the full list with `openssl rand` snippets if you're setting them by hand.

## Production checklist

- `ENVIRONMENT=production` **requires** `ALGORITHM` to be an asymmetric
  algorithm (e.g. `RS256`) with `JWT_PRIVATE_KEY`/`JWT_PUBLIC_KEY` set — the
  app refuses to start otherwise (`backend/app/core/config.py`,
  `validate_prod_algorithm` / `validate_jwt_keys`). See `docs/DEPLOYMENT.md`.
- `ENCRYPTION_KEY` must be set and must differ from `SECRET_KEY`.
- Change every `MINIO_*`, `POSTGRES_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`, and
  `FLOWER_BASIC_AUTH` default before exposing the stack beyond localhost.
