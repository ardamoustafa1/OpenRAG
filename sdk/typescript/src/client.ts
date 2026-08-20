import { errorFromStatus, OpenRAGConnectionError } from './errors';
import type {
  ApiKey,
  ApiKeyCreateResponse,
  ChatStreamEvent,
  Collection,
  Conversation,
  CreateUserRequest,
  DashboardSummary,
  DocumentRecord,
  DocumentUploadResponse,
  EvaluationCase,
  EvaluationResponse,
  MessageResponse,
  SendMessageOptions,
  TenantSettingsResponse,
  TokenPair,
  UsageReport,
  User,
  WebhookEvent,
  WebhookResponse,
} from './types';

export * from './types';
export * from './errors';

/** The prefix every v1 router is mounted under (`settings.API_V1_STR`). */
export const API_V1_PREFIX = '/api/v1';

/** Transient statuses worth retrying. */
const RETRYABLE_STATUS = new Set([429, 500, 502, 503, 504]);

export interface OpenRAGConfig {
  /**
   * API key in `"<prefix>.<raw_key>"` form, sent as `X-API-Key` — the header
   * `get_current_user` actually reads. Supply this or `accessToken`.
   */
  apiKey?: string;
  /** JWT from `POST /auth/login`, sent as `Authorization: Bearer`. */
  accessToken?: string;
  /** Optional `X-Tenant-ID`; must match the caller's own tenant. */
  tenantId?: string;
  /** With or without the `/api/v1` suffix — it is normalised either way. */
  baseUrl?: string;
  /** Retries for 429/5xx and network errors. Default 3. */
  maxRetries?: number;
  /** Base backoff in ms; delay is `backoffMs * 2^attempt` with jitter. */
  backoffMs?: number;
  /** Upper bound on a single backoff delay. Default 30_000. */
  maxBackoffMs?: number;
  /** Injectable `fetch` (tests, proxies, non-global-fetch runtimes). */
  fetch?: typeof fetch;
}

const sleep = (ms: number): Promise<void> =>
  new Promise((resolve) => setTimeout(resolve, ms));

function normalizeBaseUrl(baseUrl: string): string {
  const trimmed = baseUrl.replace(/\/+$/, '');
  return trimmed.endsWith(API_V1_PREFIX) ? trimmed : `${trimmed}${API_V1_PREFIX}`;
}

function parseRetryAfter(response: Response): number | undefined {
  const raw = response.headers?.get?.('Retry-After');
  if (!raw) return undefined;
  const seconds = Number(raw);
  return Number.isFinite(seconds) ? seconds : undefined;
}

/**
 * Client for the OpenRAG enterprise RAG platform.
 *
 * Every path below maps onto a route that exists in `backend/app/api/v1`.
 */
export class OpenRAGClient {
  private readonly apiKey?: string;
  private readonly accessToken?: string;
  private readonly tenantId?: string;
  private readonly maxRetries: number;
  private readonly backoffMs: number;
  private readonly maxBackoffMs: number;
  private readonly fetchImpl: typeof fetch;

  readonly baseUrl: string;

  constructor(config: OpenRAGConfig) {
    if (!config.apiKey && !config.accessToken) {
      throw new Error('Either apiKey or accessToken must be provided');
    }
    this.apiKey = config.apiKey;
    this.accessToken = config.accessToken;
    this.tenantId = config.tenantId;
    this.baseUrl = normalizeBaseUrl(config.baseUrl || 'https://api.openrag.com');
    this.maxRetries = config.maxRetries ?? 3;
    this.backoffMs = config.backoffMs ?? 500;
    this.maxBackoffMs = config.maxBackoffMs ?? 30_000;
    this.fetchImpl = config.fetch ?? globalThis.fetch;

    if (typeof this.fetchImpl !== 'function') {
      throw new Error(
        'No fetch implementation available — pass one via config.fetch',
      );
    }
  }

  private get authHeaders(): Record<string, string> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (this.apiKey) headers['X-API-Key'] = this.apiKey;
    if (this.accessToken) headers['Authorization'] = `Bearer ${this.accessToken}`;
    if (this.tenantId) headers['X-Tenant-ID'] = this.tenantId;
    return headers;
  }

  private backoffDelay(attempt: number, retryAfter?: number): number {
    if (retryAfter !== undefined) {
      return Math.min(retryAfter * 1000, this.maxBackoffMs);
    }
    const ceiling = Math.min(this.backoffMs * 2 ** attempt, this.maxBackoffMs);
    // Full jitter — avoids a thundering herd when many clients retry at once.
    return Math.random() * ceiling;
  }

  private static async describeError(
    response: Response,
  ): Promise<{ message: string; payload: unknown }> {
    const text = await response.text().catch(() => '');
    if (!text) {
      return { message: response.statusText || `HTTP ${response.status}`, payload: null };
    }
    try {
      const payload = JSON.parse(text);
      const detail = payload?.detail;
      const message =
        typeof detail === 'string'
          ? detail
          : detail !== undefined
            ? JSON.stringify(detail)
            : text;
      return { message, payload };
    } catch {
      return { message: text, payload: null };
    }
  }

  private async throwForStatus(response: Response): Promise<never> {
    const { message, payload } = await OpenRAGClient.describeError(response);
    throw errorFromStatus(
      response.status,
      message,
      payload,
      response.headers?.get?.('X-Request-ID') ?? undefined,
      parseRetryAfter(response),
    );
  }

  /**
   * Perform a request, retrying 429/5xx and network failures with exponential
   * backoff. Returns the raw `Response` so callers can stream or parse it.
   */
  private async fetchWithRetry(
    url: string,
    options: RequestInit,
  ): Promise<Response> {
    let lastError: Error | undefined;

    for (let attempt = 0; attempt <= this.maxRetries; attempt++) {
      let response: Response;
      try {
        response = await this.fetchImpl(url, options);
      } catch (error) {
        lastError = new OpenRAGConnectionError(
          `Request to ${url} failed: ${(error as Error)?.message ?? error}`,
        );
        if (attempt === this.maxRetries) break;
        await sleep(this.backoffDelay(attempt));
        continue;
      }

      if (response.ok) return response;

      if (RETRYABLE_STATUS.has(response.status) && attempt < this.maxRetries) {
        const retryAfter = parseRetryAfter(response);
        // Drain the body so the connection can be reused.
        await response.text().catch(() => '');
        await sleep(this.backoffDelay(attempt, retryAfter));
        continue;
      }

      await this.throwForStatus(response);
    }

    throw lastError ?? new OpenRAGConnectionError('Request failed after retries');
  }

  /** Issue a request and decode the JSON body. */
  async request<T = unknown>(
    path: string,
    options: RequestInit = {},
  ): Promise<T> {
    const normalizedPath = path.startsWith('/') ? path : `/${path}`;
    const response = await this.fetchWithRetry(`${this.baseUrl}${normalizedPath}`, {
      ...options,
      headers: { ...this.authHeaders, ...(options.headers as Record<string, string>) },
    });

    const text = await response.text();
    return (text ? JSON.parse(text) : null) as T;
  }

  private jsonRequest<T>(path: string, method: string, body?: unknown): Promise<T> {
    return this.request<T>(path, {
      method,
      headers: { 'Content-Type': 'application/json' },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  }

  /* ---------------------------------------------------------------- */
  /* Authentication — /auth                                            */
  /* ---------------------------------------------------------------- */

  async login(email: string, password: string): Promise<TokenPair> {
    return this.jsonRequest<TokenPair>('/auth/login', 'POST', { email, password });
  }

  async loginMfa(
    email: string,
    password: string,
    mfaCode: string,
  ): Promise<TokenPair> {
    return this.jsonRequest<TokenPair>('/auth/login/mfa', 'POST', {
      email,
      password,
      mfa_code: mfaCode,
    });
  }

  async refresh(refreshToken: string): Promise<TokenPair> {
    return this.jsonRequest<TokenPair>('/auth/refresh', 'POST', {
      refresh_token: refreshToken,
    });
  }

  async getMe(): Promise<User> {
    return this.request<User>('/auth/me');
  }

  async updateMe(name: string): Promise<User> {
    return this.jsonRequest<User>('/auth/me', 'PATCH', { name });
  }

  /* ---------------------------------------------------------------- */
  /* Collections — /collections                                        */
  /* ---------------------------------------------------------------- */

  /** `GET /collections` — the backend returns every collection, unpaginated. */
  async getCollections(): Promise<Collection[]> {
    return this.request<Collection[]>('/collections');
  }

  async createCollection(
    name: string,
    description: string | null = null,
  ): Promise<Collection> {
    return this.jsonRequest<Collection>('/collections', 'POST', {
      name,
      description,
    });
  }

  async deleteCollection(collectionId: string): Promise<MessageResponse> {
    return this.jsonRequest<MessageResponse>(
      `/collections/${collectionId}`,
      'DELETE',
    );
  }

  /* ---------------------------------------------------------------- */
  /* Documents — /collections/{id}/documents...                        */
  /* ---------------------------------------------------------------- */

  async getDocuments(collectionId: string): Promise<DocumentRecord[]> {
    return this.request<DocumentRecord[]>(
      `/collections/${collectionId}/documents`,
    );
  }

  /**
   * Upload a file for asynchronous ingestion.
   *
   * `Content-Type` is deliberately left unset so `fetch` can generate the
   * multipart boundary itself.
   */
  async uploadDocument(
    collectionId: string,
    formData: FormData,
  ): Promise<DocumentUploadResponse> {
    const response = await this.fetchWithRetry(
      `${this.baseUrl}/collections/${collectionId}/documents/upload`,
      { method: 'POST', headers: this.authHeaders, body: formData },
    );
    return (await response.json()) as DocumentUploadResponse;
  }

  async deleteDocument(
    collectionId: string,
    documentId: string,
  ): Promise<MessageResponse> {
    return this.jsonRequest<MessageResponse>(
      `/collections/${collectionId}/documents/${documentId}`,
      'DELETE',
    );
  }

  /** Re-queue ingestion for a document currently in `failed` state. */
  async retryDocument(
    collectionId: string,
    documentId: string,
  ): Promise<MessageResponse> {
    return this.jsonRequest<MessageResponse>(
      `/collections/${collectionId}/documents/${documentId}/retry`,
      'POST',
    );
  }

  /* ---------------------------------------------------------------- */
  /* Conversations & chat                                              */
  /* ---------------------------------------------------------------- */

  /** `title` is a query parameter on the backend route, not a body field. */
  async createConversation(title = 'New Conversation'): Promise<Conversation> {
    const params = new URLSearchParams({ title });
    return this.jsonRequest<Conversation>(
      `/conversations?${params.toString()}`,
      'POST',
    );
  }

  /**
   * `POST /conversations/{id}/messages` — streams the SSE reply.
   *
   * This is the single streaming implementation in the SDK; `ChatClient`
   * delegates here rather than reimplementing SSE parsing.
   */
  streamMessage(
    conversationId: string,
    content: string,
    options: SendMessageOptions,
  ): AsyncGenerator<ChatStreamEvent, void, unknown> {
    return this.streamSSE(
      `/conversations/${conversationId}/messages`,
      OpenRAGClient.buildChatBody(content, options),
    );
  }

  /** `POST /chat/quick` — stateless streaming chat, nothing is persisted. */
  quickChat(
    content: string,
    options: SendMessageOptions,
  ): AsyncGenerator<ChatStreamEvent, void, unknown> {
    return this.streamSSE(
      '/chat/quick',
      OpenRAGClient.buildChatBody(content, options),
    );
  }

  /**
   * @deprecated The backend has no top-level chat-completions route. Kept as a
   * thin alias for {@link quickChat}; prefer `quickChat` or `streamMessage`.
   */
  chatStream(
    collectionId: string,
    prompt: string,
  ): AsyncGenerator<ChatStreamEvent, void, unknown> {
    return this.quickChat(prompt, { collectionId });
  }

  private static buildChatBody(
    content: string,
    options: SendMessageOptions,
  ): Record<string, unknown> {
    if (!options.collectionId && !options.collectionIds?.length) {
      throw new Error('collectionId or collectionIds is required');
    }
    return {
      content,
      collection_id: options.collectionId ?? null,
      collection_ids: options.collectionIds ?? null,
    };
  }

  /**
   * Open an SSE stream and yield decoded events.
   *
   * Uses the WHATWG `ReadableStream` reader on `Response.body`, which is
   * available both in browsers and in Node 18+ `fetch`. Retries only cover the
   * connection/handshake phase — retrying mid-stream would duplicate tokens.
   */
  private async *streamSSE(
    path: string,
    body: unknown,
  ): AsyncGenerator<ChatStreamEvent, void, unknown> {
    const response = await this.fetchWithRetry(`${this.baseUrl}${path}`, {
      method: 'POST',
      headers: {
        ...this.authHeaders,
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      },
      body: JSON.stringify(body),
    });

    if (!response.body) {
      // Some runtimes (and some mocks) expose only the buffered text.
      const text = await response.text();
      yield* OpenRAGClient.parseSSEChunk(text);
      return;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? '';

        for (const line of lines) {
          const event = OpenRAGClient.parseSSELine(line);
          if (event === 'done') return;
          if (event) yield event;
        }
      }

      // Flush whatever the server left without a trailing newline.
      const trailing = OpenRAGClient.parseSSELine(buffer);
      if (trailing && trailing !== 'done') yield trailing;
    } finally {
      reader.releaseLock?.();
    }
  }

  /** Decode one SSE line. Returns `'done'` for the terminator, `null` to skip. */
  private static parseSSELine(line: string): ChatStreamEvent | 'done' | null {
    if (!line.startsWith('data:')) return null;
    const data = line.slice(5).trim();
    if (!data) return null;
    if (data === '[DONE]') return 'done';
    try {
      return JSON.parse(data) as ChatStreamEvent;
    } catch {
      // A malformed frame must not abort an otherwise healthy stream.
      return { type: 'raw', content: data };
    }
  }

  private static *parseSSEChunk(text: string): Generator<ChatStreamEvent> {
    for (const line of text.split('\n')) {
      const event = OpenRAGClient.parseSSELine(line);
      if (event === 'done') return;
      if (event) yield event;
    }
  }

  /* ---------------------------------------------------------------- */
  /* Users — /users                                                    */
  /* ---------------------------------------------------------------- */

  async getUsers(): Promise<User[]> {
    return this.request<User[]>('/users');
  }

  async createUser(user: CreateUserRequest): Promise<User> {
    return this.jsonRequest<User>('/users', 'POST', user);
  }

  /* ---------------------------------------------------------------- */
  /* API keys — /api-keys                                              */
  /* ---------------------------------------------------------------- */

  async getApiKeys(): Promise<ApiKey[]> {
    return this.request<ApiKey[]>('/api-keys');
  }

  /** `raw_key` in the response is returned exactly once — store it now. */
  async createApiKey(
    name: string,
    permissions: string[] = [],
    expiresAt: string | null = null,
  ): Promise<ApiKeyCreateResponse> {
    return this.jsonRequest<ApiKeyCreateResponse>('/api-keys', 'POST', {
      name,
      permissions,
      expires_at: expiresAt,
    });
  }

  async revokeApiKey(keyId: string): Promise<MessageResponse> {
    return this.jsonRequest<MessageResponse>(`/api-keys/${keyId}`, 'DELETE');
  }

  /* ---------------------------------------------------------------- */
  /* Tenant admin — /admin                                             */
  /* ---------------------------------------------------------------- */

  async getDashboard(): Promise<DashboardSummary> {
    return this.request<DashboardSummary>('/admin/dashboard');
  }

  async getUsage(): Promise<UsageReport> {
    return this.request<UsageReport>('/admin/usage');
  }

  async getTenantSettings(): Promise<TenantSettingsResponse> {
    return this.request<TenantSettingsResponse>('/admin/settings');
  }

  async updateTenantSettings(
    settings: Record<string, unknown>,
  ): Promise<TenantSettingsResponse> {
    return this.jsonRequest<TenantSettingsResponse>(
      '/admin/settings',
      'PATCH',
      settings,
    );
  }

  /* ---------------------------------------------------------------- */
  /* Webhooks & evaluation                                             */
  /* ---------------------------------------------------------------- */

  async createWebhook(
    url: string,
    events: WebhookEvent[],
    options: { isActive?: boolean; secret?: string } = {},
  ): Promise<WebhookResponse> {
    return this.jsonRequest<WebhookResponse>('/webhooks', 'POST', {
      url,
      events,
      is_active: options.isActive ?? true,
      secret: options.secret ?? null,
    });
  }

  async testWebhook(webhookId: string): Promise<MessageResponse> {
    return this.jsonRequest<MessageResponse>(
      `/webhooks/${webhookId}/test`,
      'POST',
    );
  }

  async runEvaluation(
    cases: EvaluationCase[],
    k = 10,
  ): Promise<EvaluationResponse> {
    return this.jsonRequest<EvaluationResponse>('/evaluation/run', 'POST', {
      k,
      cases,
    });
  }

  async getEvaluationMetrics(): Promise<EvaluationResponse> {
    return this.request<EvaluationResponse>('/evaluation/metrics');
  }
}
