/**
 * Error hierarchy for the OpenRAG TypeScript SDK.
 *
 * Mirrors `openrag.exceptions` in the Python SDK so both clients expose the
 * same failure taxonomy.
 */

export class OpenRAGError extends Error {
  constructor(message: string) {
    super(message);
    this.name = new.target.name;
    // Required for `instanceof` to work when targeting ES5-era output.
    Object.setPrototypeOf(this, new.target.prototype);
  }
}

/** Network-level failure, raised only after the retry budget is exhausted. */
export class OpenRAGConnectionError extends OpenRAGError {}

/** Non-2xx response from the API. */
export class OpenRAGAPIError extends OpenRAGError {
  readonly statusCode: number;
  readonly payload: unknown;
  readonly requestId?: string;

  constructor(
    statusCode: number,
    message: string,
    payload?: unknown,
    requestId?: string,
  ) {
    super(`[${statusCode}] ${message}`);
    this.statusCode = statusCode;
    this.payload = payload;
    this.requestId = requestId;
  }
}

/** 401/403 — invalid credentials, revoked token, or wrong tenant. */
export class OpenRAGAuthError extends OpenRAGAPIError {}

/** 404 — the collection/document/conversation does not exist. */
export class OpenRAGNotFoundError extends OpenRAGAPIError {}

/** 400/409/413/422 — the request was rejected as malformed. */
export class OpenRAGValidationError extends OpenRAGAPIError {}

/** 429 — rate limit or tenant quota exceeded. */
export class OpenRAGRateLimitError extends OpenRAGAPIError {
  readonly retryAfter?: number;

  constructor(
    statusCode: number,
    message: string,
    payload?: unknown,
    requestId?: string,
    retryAfter?: number,
  ) {
    super(statusCode, message, payload, requestId);
    this.retryAfter = retryAfter;
  }
}

/** 5xx — the platform failed to handle an otherwise valid request. */
export class OpenRAGServerError extends OpenRAGAPIError {}

/** Build the right error subclass for a status code. */
export function errorFromStatus(
  statusCode: number,
  message: string,
  payload?: unknown,
  requestId?: string,
  retryAfter?: number,
): OpenRAGAPIError {
  if (statusCode === 401 || statusCode === 403) {
    return new OpenRAGAuthError(statusCode, message, payload, requestId);
  }
  if (statusCode === 404) {
    return new OpenRAGNotFoundError(statusCode, message, payload, requestId);
  }
  if (statusCode === 429) {
    return new OpenRAGRateLimitError(
      statusCode,
      message,
      payload,
      requestId,
      retryAfter,
    );
  }
  if ([400, 409, 413, 422].includes(statusCode)) {
    return new OpenRAGValidationError(statusCode, message, payload, requestId);
  }
  if (statusCode >= 500) {
    return new OpenRAGServerError(statusCode, message, payload, requestId);
  }
  return new OpenRAGAPIError(statusCode, message, payload, requestId);
}
