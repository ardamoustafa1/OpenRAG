/**
 * Response shapes returned by the OpenRAG backend (`backend/app/api/v1`).
 *
 * These mirror the SQLAlchemy models / Pydantic schemas the API actually
 * serialises, so callers get real types instead of `any`.
 */

/** `DocumentCollection` — `GET/POST /collections`. */
export interface Collection {
  id: string;
  tenant_id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at?: string | null;
}

export type DocumentStatus = 'processing' | 'completed' | 'failed';

/** `Document` — `GET /collections/{collection_id}/documents`. */
export interface DocumentRecord {
  id: string;
  tenant_id: string;
  collection_id: string;
  original_filename: string;
  mime_type: string;
  file_size: number;
  storage_path: string;
  status: DocumentStatus;
  created_by?: string | null;
  created_at?: string;
  error_message?: string | null;
}

/** `POST /collections/{collection_id}/documents/upload`. */
export interface DocumentUploadResponse {
  message: string;
  document_id: string;
}

/** Generic `{"message": ...}` acknowledgement used by delete/retry routes. */
export interface MessageResponse {
  message: string;
}

/** `Conversation` — `POST /conversations`. */
export interface Conversation {
  id: string;
  tenant_id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at?: string | null;
}

export type MessageRole = 'user' | 'assistant' | 'system';

/** A persisted chat turn. */
export interface Message {
  id: string;
  conversation_id: string;
  role: MessageRole;
  content: string;
  source_chunks?: Source[] | null;
  model_id?: string | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  total_tokens?: number | null;
  created_at?: string;
}

/** A retrieved chunk surfaced as a citation source. */
export interface Source {
  document_id?: string;
  chunk_id?: string;
  filename?: string;
  page?: number | null;
  score?: number;
  content?: string;
  [key: string]: unknown;
}

/* ------------------------------------------------------------------ */
/* SSE events emitted by POST /conversations/{id}/messages and         */
/* POST /chat/quick                                                    */
/* ------------------------------------------------------------------ */

export interface TokenEvent {
  type: 'token';
  content: string;
}

/** Emitted when Corrective RAG rewrote the query or re-retrieved. */
export interface CorrectionEvent {
  type: 'correction';
  actions: string[];
  confidence: number;
}

/** Emitted just before `[DONE]` with the answer's groundedness report. */
export interface GroundingEvent {
  type: 'grounding';
  groundedness: number;
  citations: Array<Record<string, unknown>>;
}

/** Emitted when PromptGuard blocks the request (still HTTP 200). */
export interface ErrorEvent {
  type: 'error';
  content: string;
}

/** Fallback for a frame that was not valid JSON. */
export interface RawEvent {
  type: 'raw';
  content: string;
}

export type ChatStreamEvent =
  | TokenEvent
  | CorrectionEvent
  | GroundingEvent
  | ErrorEvent
  | RawEvent
  | { type: string; [key: string]: unknown };

/** Request body of both streaming chat routes (`SendMessageRequest`). */
export interface SendMessageOptions {
  collectionId?: string;
  collectionIds?: string[];
}

/* ------------------------------------------------------------------ */
/* Users, API keys, auth                                               */
/* ------------------------------------------------------------------ */

export type UserRole = 'super_admin' | 'tenant_admin' | 'member' | string;

/** `UserResponse` — `GET /users`, `GET /auth/me`. */
export interface User {
  id: string;
  tenant_id: string;
  email: string;
  name: string;
  role: UserRole;
  is_active: boolean;
  mfa_enabled: boolean;
  sso_provider: string | null;
  created_at: string;
  last_login_at: string | null;
}

export interface CreateUserRequest {
  email: string;
  name: string;
  role: UserRole;
  password?: string | null;
}

/** `ApiKeyResponse` — `GET /api-keys`. */
export interface ApiKey {
  id: string;
  name: string;
  key_prefix: string;
  permissions: string[];
  user_id: string | null;
  last_used_at: string | null;
  is_active: boolean;
  expires_at: string | null;
  created_at: string;
}

/** `ApiKeyCreateResponse` — `raw_key` is returned exactly once. */
export interface ApiKeyCreateResponse {
  id: string;
  name: string;
  key_prefix: string;
  raw_key: string;
  permissions: string[];
  expires_at: string | null;
  created_at: string;
}

/** `Token` — `POST /auth/login`, `/auth/login/mfa`, `/auth/refresh`. */
export interface TokenPair {
  access_token: string;
  refresh_token?: string | null;
  token_type: string;
}

/* ------------------------------------------------------------------ */
/* Tenant admin                                                        */
/* ------------------------------------------------------------------ */

/** `GET /admin/dashboard`. */
export interface DashboardSummary {
  users: number;
  documents: number;
  conversations: number;
  tokens_used_this_month: number;
}

export interface QuotaBucket {
  used: number;
  limit: number;
  percentage: number;
}

/** `GET /admin/usage`. */
export interface UsageReport {
  tokens: QuotaBucket;
  documents: QuotaBucket;
  users: QuotaBucket;
}

/** `GET /admin/settings` / `PATCH /admin/settings`. */
export interface TenantSettingsResponse {
  settings: Record<string, unknown>;
  message?: string;
}

/* ------------------------------------------------------------------ */
/* Webhooks & evaluation                                               */
/* ------------------------------------------------------------------ */

export type WebhookEvent =
  | 'document.ingested'
  | 'document.failed'
  | 'chat.completed';

export interface WebhookResponse {
  id: string;
  url: string;
  events: WebhookEvent[];
  is_active: boolean;
  secret: string;
}

export interface EvaluationCase {
  query: string;
  ranked_ids: string[];
  relevant_ids: string[];
}

/** `EvaluationResponse` — `/evaluation/run`, `/evaluation/metrics`. */
export interface EvaluationResponse {
  hit_rate: number;
  mrr: number;
  ndcg: number;
  k: number;
  num_queries: number;
  faithfulness_score: number;
  context_precision: number;
  context_recall: number;
}
