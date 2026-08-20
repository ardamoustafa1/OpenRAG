/**
 * Shared API helpers.
 *
 * By default requests go to the relative `/api/v1` path, which Next.js rewrites
 * to the FastAPI backend (see next.config.mjs). When NEXT_PUBLIC_API_URL is set
 * (e.g. the browser talks to the backend directly, or for full-page redirects
 * such as the OIDC SSO flow) that origin is used instead.
 */

const rawBase = process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ?? "";

/** Base URL for v1 API calls, e.g. "/api/v1" or "https://api.example.com/api/v1". */
export const API_BASE = `${rawBase}/api/v1`;

/** Builds an absolute-or-relative URL for a v1 API path ("/collections"). */
export function apiUrl(path: string): string {
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

/**
 * Extracts a human-readable message out of a failed API response.
 * FastAPI returns `{ detail: string }` or `{ detail: [{msg, loc}, ...] }`.
 */
export async function extractApiError(
  response: Response,
  fallback = "Request failed"
): Promise<string> {
  let detail: unknown;
  try {
    const body = await response.json();
    detail = (body as { detail?: unknown })?.detail;
  } catch {
    detail = undefined;
  }
  return formatDetail(detail, response.status, fallback);
}

/** Same as extractApiError but for an already-parsed body (used by XHR paths). */
export function formatApiError(
  rawBody: string,
  status: number,
  fallback = "Request failed"
): string {
  let detail: unknown;
  try {
    detail = (JSON.parse(rawBody) as { detail?: unknown })?.detail;
  } catch {
    detail = undefined;
  }
  return formatDetail(detail, status, fallback);
}

function formatDetail(detail: unknown, status: number, fallback: string): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => (d as { msg?: string })?.msg)
      .filter((m): m is string => Boolean(m));
    if (msgs.length) return msgs.join(", ");
  }
  return `${fallback} (HTTP ${status})`;
}

export interface Collection {
  id: string;
  name: string;
  description?: string | null;
  document_count?: number;
}
