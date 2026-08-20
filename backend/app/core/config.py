from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application Settings.
    These are read from the environment variables, prioritizing a `.env` file if present.
    """

    # Environment
    ENVIRONMENT: Literal["development", "staging", "production"] = Field(
        default="development", description="Current execution environment"
    )
    API_V1_STR: str = Field(default="/api/v1", description="API v1 prefix string")
    LOG_LEVEL: str = Field(
        default="INFO",
        description="Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)",
    )

    # Database (PostgreSQL)
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/rag_db",
        description="PostgreSQL Connection URL (using asyncpg)",
    )

    # Redis
    REDIS_URL: str = Field(
        default="redis://localhost:6379/0",
        description="Redis Connection URL for Celery broker and caching",
    )

    # Vector Database (Qdrant)
    QDRANT_HOST: str = Field(
        default="localhost", description="Host where Qdrant is running"
    )
    QDRANT_PORT: int = Field(
        default=6333, description="Port where Qdrant is accessible via REST API"
    )

    # Object Storage (MinIO)
    MINIO_ENDPOINT: str = Field(
        default="localhost:9000", description="MinIO endpoint without scheme"
    )
    MINIO_ACCESS_KEY: str = Field(default="admin", description="MinIO access key")
    MINIO_SECRET_KEY: str = Field(default="admin123", description="MinIO secret key")
    MINIO_SECURE: bool = Field(
        default=False, description="Set to True if MinIO is served over HTTPS"
    )
    MINIO_BUCKET_NAME: str = Field(
        default="documents", description="Default MinIO bucket for uploaded documents"
    )

    # LLM Services
    OLLAMA_BASE_URL: str = Field(
        default="http://localhost:11434",
        description="Base URL for local Ollama instance",
    )
    LITELLM_BASE_URL: str | None = Field(
        default=None, description="Optional Base URL for LiteLLM proxy"
    )

    # Security & Auth
    SECRET_KEY: str = Field(
        ...,
        description="Secret key for JWT token signing",  # Required field
    )
    SECRET_KEY_PREVIOUS: str | None = Field(
        default=None,
        description=(
            "Previous JWT signing key, kept for zero-downtime rotation: tokens "
            "are always SIGNED with SECRET_KEY, but VERIFIED against SECRET_KEY "
            "first and this key second. Set this to the old SECRET_KEY value "
            "when rotating, so sessions issued before the rotation still validate "
            "until they naturally expire."
        ),
    )
    ALGORITHM: str = Field(
        default="HS256",
        description="Algorithm used to sign JWTs (use RS256 in prod with RSA keys)",
    )
    JWT_PRIVATE_KEY: str | None = Field(
        default=None,
        description=(
            "PEM-encoded RSA private key used to SIGN JWTs when ALGORITHM is an "
            "asymmetric algorithm (RS256/RS384/RS512). Ignored for HS256. "
            "Generate with: openssl genpkey -algorithm RSA -pkeyopt "
            "rsa_keygen_bits:2048 -out jwt_private.pem"
        ),
    )
    JWT_PUBLIC_KEY: str | None = Field(
        default=None,
        description=(
            "PEM-encoded RSA public key used to VERIFY JWTs when ALGORITHM is an "
            "asymmetric algorithm. Ignored for HS256. Generate with: "
            "openssl rsa -pubout -in jwt_private.pem -out jwt_public.pem"
        ),
    )
    JWT_PUBLIC_KEY_PREVIOUS: str | None = Field(
        default=None,
        description=(
            "Previous RSA public key, kept for zero-downtime keypair rotation. "
            "Tokens are always signed with JWT_PRIVATE_KEY but verified against "
            "JWT_PUBLIC_KEY first and this key second."
        ),
    )

    # Data-at-rest encryption. Deliberately SEPARATE from SECRET_KEY: the JWT
    # signing key and the column-encryption key have different blast radii and
    # different rotation cadences, so sharing one value means rotating the JWT
    # key silently re-keys (and can strand) every encrypted database column.
    ENCRYPTION_KEY: str = Field(
        default="",
        description=(
            "Required. Secret used to derive the Fernet key that encrypts "
            "sensitive database columns (e.g. users.mfa_secret). MUST be "
            "different from SECRET_KEY. Generate with: openssl rand -hex 32"
        ),
    )
    ENCRYPTION_KEY_PREVIOUS: str | None = Field(
        default=None,
        description=(
            "Previous ENCRYPTION_KEY, kept for zero-downtime rotation: columns "
            "are always ENCRYPTED with ENCRYPTION_KEY but DECRYPTED against "
            "ENCRYPTION_KEY first and this key second, so existing rows stay "
            "readable until they have been re-encrypted."
        ),
    )
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=60,
        description="Access token expiration time in minutes (default 60 min)",
    )
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(
        default=7, description="Refresh token expiration time in days"
    )

    # Secrets Management
    SECRETS_PROVIDER: Literal["env", "vault"] = Field(
        default="env",
        description=(
            "Where secret values (SECRET_KEY, DATABASE_URL, SMTP/Stripe/Langfuse "
            "credentials, ...) are sourced from. 'env' reads them from environment "
            "variables/.env as normal. 'vault' additionally overrides them at "
            "startup with values read from a HashiCorp Vault KV v2 mount."
        ),
    )
    VAULT_ADDR: str | None = Field(
        default=None, description="Vault server address, e.g. http://vault:8200"
    )
    VAULT_TOKEN: str | None = Field(
        default=None, description="Vault authentication token"
    )
    VAULT_NAMESPACE: str | None = Field(
        default=None, description="Vault Enterprise namespace, if applicable"
    )
    VAULT_KV_MOUNT: str = Field(default="secret", description="Vault KV v2 mount point")
    VAULT_SECRET_PATH: str = Field(
        default="openrag/backend",
        description="Path within the KV mount holding this backend's secrets",
    )

    # CORS
    CORS_ALLOW_ORIGINS: list[str] = Field(
        default=["http://localhost:3000"],
        description="Allowed CORS origins. In production, set explicitly to your domain(s).",
    )
    ALLOWED_HOSTS: list[str] = Field(
        default=["localhost", "127.0.0.1", "api.localhost", "app.localhost"],
        description="Allowed hosts for TrustedHostMiddleware",
    )

    # Frontend URL (used in email links)
    FRONTEND_URL: str = Field(
        default="http://localhost:3000",
        description="Base URL of the frontend application (used in email reset links)",
    )

    # Email / SMTP
    SMTP_HOST: str = Field(
        default="",
        description="SMTP server hostname (e.g., smtp.sendgrid.net). Leave empty to use dev logging mode.",
    )
    SMTP_PORT: int = Field(
        default=587, description="SMTP server port (587 for STARTTLS, 465 for SSL)"
    )
    SMTP_USER: str = Field(
        default="", description="SMTP authentication username or API key"
    )
    SMTP_PASSWORD: str = Field(
        default="", description="SMTP authentication password or API key value"
    )
    EMAIL_FROM_ADDRESS: str = Field(
        default="noreply@openrag.com", description="From address for outbound emails"
    )
    EMAIL_FROM_NAME: str = Field(
        default="OpenRAG", description="From display name for outbound emails"
    )

    # Billing (Stripe)
    STRIPE_API_KEY: str | None = Field(
        default=None, description="Stripe API secret key for billing"
    )
    STRIPE_WEBHOOK_SECRET: str | None = Field(
        default=None,
        description="Stripe webhook endpoint secret for signature verification",
    )

    # Slack Integration
    SLACK_SIGNING_SECRET: str | None = Field(
        default=None, description="Slack signing secret for verifying webhook payloads"
    )
    SLACK_BOT_TOKEN: str | None = Field(
        default=None, description="Slack Bot User OAuth Token for sending messages"
    )

    # RAG Pipeline
    EMBEDDING_MODEL: str = Field(
        default="bge-m3", description="Embedding model name served via LiteLLM proxy"
    )
    HYDE_MODEL: str = Field(
        default="phi-4-mini",
        description="Fast lightweight model used for HyDE and query expansion",
    )
    RERANKER_MODEL: str = Field(
        default="BAAI/bge-reranker-v2-m3",
        description="Cross-encoder model for reranking (multilingual by default)",
    )
    RERANKER_MIN_SCORE: float = Field(
        default=0.3, description="Minimum cross-encoder score to keep a chunk"
    )
    RAG_DENSE_WEIGHT: float = Field(
        default=1.0, description="Weight of dense (vector) results in RRF fusion"
    )
    RAG_SPARSE_WEIGHT: float = Field(
        default=0.8, description="Weight of sparse (BM25) results in RRF fusion"
    )
    RAG_MULTI_QUERY_ENABLED: bool = Field(
        default=True,
        description="Enable RAG-Fusion: expand the query into paraphrases and fuse results",
    )
    RAG_MULTI_QUERY_COUNT: int = Field(
        default=2,
        description="Number of paraphrased queries to generate (in addition to the original)",
    )
    RAG_SEMANTIC_CACHE_ENABLED: bool = Field(
        default=True,
        description="Enable Redis-backed semantic cache for retrieval results",
    )
    RAG_SEMANTIC_CACHE_THRESHOLD: float = Field(
        default=0.97,
        description="Cosine similarity threshold for a semantic cache hit (0-1)",
    )
    RAG_SEMANTIC_CACHE_TTL_SECONDS: int = Field(
        default=3600, description="TTL for semantic cache entries in seconds"
    )
    # PII Detection & Redaction
    PII_REDACTION_ENABLED: bool = Field(
        default=True,
        description="Global kill switch for PII scanning at ingestion and in logs",
    )
    PII_DEFAULT_MODE: Literal["off", "mask", "hash"] = Field(
        default="mask",
        description=(
            "Default per-tenant PII redaction mode applied to ingested document "
            "chunks. Overridable per-tenant via tenant.settings.pii_redaction_mode. "
            "'off' disables redaction, 'mask' replaces PII with a type label, "
            "'hash' replaces PII with an irreversible fingerprint."
        ),
    )

    # ── Data retention ──
    DATA_RETENTION_MESSAGE_DAYS: int = Field(
        default=730,
        description=(
            "Default age (days) after which chat messages are purged by the "
            "daily retention job. Overridable per-tenant via "
            "tenant.settings.data_retention.message_retention_days."
        ),
    )
    DATA_RETENTION_AUDIT_LOG_DAYS: int = Field(
        default=1825,
        description=(
            "Default age (days) after which audit log entries are purged. Not "
            "tenant-overridable — audit logs are a compliance record, not "
            "tenant-scoped by RLS."
        ),
    )

    RAG_NATIVE_SPARSE_ENABLED: bool = Field(
        default=True,
        description=(
            "Store BM25-style sparse vectors natively in Qdrant and use them for "
            "hybrid search. Falls back to the Redis BM25 index for collections "
            "created before this feature."
        ),
    )
    RAG_FRESHNESS_BOOST: float = Field(
        default=1.2,
        description="Multiplicative RRF score boost for documents newer than 30 days",
    )

    # ── Contextual Retrieval (Anthropic-style chunk situating) ──
    # Every model default below is a LOCAL open-source model served through the
    # LiteLLM proxy → Ollama/vLLM. Switching to a paid provider is purely a
    # config change (point the model name at the provider route); no code path
    # assumes a paid API.
    RAG_CONTEXTUAL_ENABLED: bool = Field(
        default=True,
        description=(
            "Prepend an LLM-generated situating sentence to each chunk before "
            "embedding/BM25 (Anthropic Contextual Retrieval). Improves recall at "
            "the cost of one cheap LLM call per chunk at ingestion time."
        ),
    )
    RAG_CONTEXTUAL_MODEL: str = Field(
        default="phi-4-mini",
        description="Fast local model used to generate per-chunk situating context",
    )
    RAG_CONTEXTUAL_MAX_DOC_CHARS: int = Field(
        default=6000,
        description=(
            "Max characters of the document overview passed to the situating "
            "prompt. Bounds cost for local models that lack prompt caching."
        ),
    )
    RAG_CONTEXTUAL_CONCURRENCY: int = Field(
        default=4,
        description="Max concurrent situating LLM calls per document during ingestion",
    )

    # ── Corrective RAG (CRAG) ──
    RAG_CRAG_ENABLED: bool = Field(
        default=True,
        description=(
            "Grade retrieval confidence before generation; if weak, rewrite the "
            "query and retry retrieval once, then abstain if still weak."
        ),
    )
    RAG_CRAG_MIN_SCORE: float = Field(
        default=0.35,
        description=(
            "Rerank-score confidence threshold. Below this the retrieval is "
            "considered weak and triggers a corrective query rewrite + retry."
        ),
    )
    RAG_CRAG_ABSTAIN_SCORE: float = Field(
        default=0.15,
        description=(
            "If confidence is still below this after the corrective retry, the "
            "generator is instructed to abstain rather than guess."
        ),
    )

    # ── Long-term conversation memory ──
    # Plain truncation silently drops the oldest turns once a conversation
    # outgrows the context budget. When enabled, those turns are summarized
    # once (folded into Conversation.summary) instead of being lost outright.
    RAG_CONVERSATION_SUMMARY_ENABLED: bool = Field(
        default=True,
        description=(
            "Summarize messages that age out of the raw context window instead "
            "of silently dropping them."
        ),
    )
    RAG_CONVERSATION_SUMMARY_MODEL: str = Field(
        default="phi-4-mini",
        description="Fast local model used to summarize aged-out conversation turns",
    )
    RAG_CONVERSATION_SUMMARY_MAX_CHARS: int = Field(
        default=1500,
        description="Max characters kept in a conversation's running summary",
    )

    # ── GraphRAG (entity co-occurrence, Postgres-backed, no Neo4j) ──
    RAG_GRAPH_ENABLED: bool = Field(
        default=True,
        description=(
            "Extract entities/relations from chunks at ingestion and expand "
            "retrieval along the entity graph for relational 'why/how' queries."
        ),
    )
    RAG_GRAPH_MODEL: str = Field(
        default="phi-4-mini",
        description="Fast local model used for entity/relation extraction",
    )
    RAG_GRAPH_MAX_NEIGHBORS: int = Field(
        default=8,
        description="Max graph-neighbor chunks to inject into a relational query",
    )

    # ── Multimodal / visual retrieval ──
    RAG_MULTIMODAL_ENABLED: bool = Field(
        default=False,
        description=(
            "Render document pages to images at ingestion and index them with a "
            "visual embedder (e.g. local ColPali). Off by default because the "
            "visual model is a heavy optional dependency; see docs/MULTIMODAL.md."
        ),
    )

    # ── Chart / figure image understanding ──
    # Tables get real row/column structure via `infer_table_structure`, but a
    # bar/line/pie chart is only a picture. When enabled, `Image`/`Figure`
    # elements are sent to a vision-capable chat model which writes a prose
    # description (chart type, axis labels, legible values, trend) that is
    # indexed with the surrounding text. Opt-in, like RAG_MULTIMODAL_ENABLED:
    # it needs a vision model (GPU) and costs one LLM call per figure.
    RAG_CHART_VISION_ENABLED: bool = Field(
        default=False,
        description=(
            "Describe embedded chart/figure images with a vision LLM at "
            "ingestion and index the description. Off by default: requires a "
            "vision-capable model and adds an LLM call per figure."
        ),
    )
    RAG_CHART_VISION_MODEL: str = Field(
        default="qwen2-vl-7b",
        description=(
            "Model used to describe chart images. Routed through the LiteLLM "
            "proxy; the model MUST support vision (multimodal image_url "
            "content), otherwise every call fails and descriptions are skipped."
        ),
    )
    RAG_CHART_VISION_MAX_IMAGE_BYTES: int = Field(
        default=5 * 1024 * 1024,
        description=(
            "Skip figure images larger than this (base64 inflates payloads ~33%)"
        ),
    )
    RAG_CHART_VISION_MAX_TOKENS: int = Field(
        default=400,
        description="Max tokens for a single chart description",
    )
    RAG_CHART_VISION_TIMEOUT_SECONDS: float = Field(
        default=60.0,
        description="Per-image timeout for the vision model call",
    )

    # ── Prompt Guardrails ──
    PROMPT_GUARD_LLM_ENABLED: bool = Field(
        default=True,
        description=(
            "Run a secondary LLM-based classification pass when heuristics "
            "see a soft signal (prompt/instructions/jailbreak-flavored "
            "wording) but no hard regex match. Fails open on any model/proxy "
            "error — heuristics remain the primary defense."
        ),
    )
    PROMPT_GUARD_LLM_MODEL: str = Field(
        default="phi-4-mini",
        description="Fast local model used for secondary prompt-injection classification",
    )

    # Observability (Langfuse)
    LANGFUSE_PUBLIC_KEY: str | None = Field(
        default=None, description="Langfuse Public Key for tracing"
    )
    LANGFUSE_SECRET_KEY: str | None = Field(
        default=None, description="Langfuse Secret Key for tracing"
    )
    LANGFUSE_HOST: str = Field(
        default="http://localhost:3000", description="Langfuse Host URL"
    )
    OTLP_ENDPOINT: str | None = Field(
        default=None,
        description="OpenTelemetry Collector Endpoint (e.g., http://otel-collector:4317)",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",  # Ignore extra env vars
    )

    @model_validator(mode="after")
    def validate_prod_algorithm(self) -> "Settings":
        if self.ENVIRONMENT == "production" and self.ALGORITHM == "HS256":
            raise ValueError(
                "HS256 algorithm is not secure enough for production. Please configure RS256 with RSA keys."
            )
        return self

    @model_validator(mode="after")
    def validate_jwt_keys(self) -> "Settings":
        """An asymmetric ALGORITHM is useless without an actual keypair — fail
        loudly at startup rather than at the first token issue/verify."""
        if self.ALGORITHM.startswith(("RS", "ES", "PS")):
            missing = [
                name
                for name, value in (
                    ("JWT_PRIVATE_KEY", self.JWT_PRIVATE_KEY),
                    ("JWT_PUBLIC_KEY", self.JWT_PUBLIC_KEY),
                )
                if not value
            ]
            if missing:
                raise ValueError(
                    f"ALGORITHM={self.ALGORITHM} requires {' and '.join(missing)} "
                    "to be set (PEM-encoded). Generate a keypair with: "
                    "openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 "
                    "-out jwt_private.pem && openssl rsa -pubout -in jwt_private.pem "
                    "-out jwt_public.pem"
                )
        return self

    @model_validator(mode="after")
    def validate_encryption_key(self) -> "Settings":
        """ENCRYPTION_KEY is mandatory and must not be an alias of SECRET_KEY."""
        if not self.ENCRYPTION_KEY:
            raise ValueError(
                "ENCRYPTION_KEY is required and must be set to a dedicated secret "
                "(separate from SECRET_KEY). Generate one with: openssl rand -hex 32"
            )
        if self.ENCRYPTION_KEY == self.SECRET_KEY:
            raise ValueError(
                "ENCRYPTION_KEY must be different from SECRET_KEY: reusing the JWT "
                "signing key to encrypt data at rest couples two secrets with "
                "different blast radii and rotation cadences."
            )
        return self


# Create a global instance of settings, then apply Vault overrides (if configured)
settings = Settings()  # type: ignore[call-arg]

if settings.SECRETS_PROVIDER == "vault":
    from app.core.secrets import bootstrap_secrets

    settings = bootstrap_secrets(settings)
