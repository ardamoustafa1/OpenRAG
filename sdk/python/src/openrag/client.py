"""Official OpenRAG Python SDK.

Every path in this module maps 1:1 onto a route that actually exists in
``backend/app/api/v1``. The backend mounts all v1 routers under
``settings.API_V1_STR`` (``/api/v1``), so the client normalises whatever base
URL it is given to end in that prefix.

Authentication follows ``app.core.dependencies.get_current_user``:

* an **API key** travels in the ``X-API-Key`` header and has the form
  ``"<prefix>.<raw_key>"`` (exactly what ``POST /api-keys`` returns as
  ``raw_key``);
* a **JWT access token** travels in ``Authorization: Bearer <token>``;
* ``X-Tenant-ID`` is optional and, when present, must match the caller's own
  tenant — the backend returns 403 otherwise.
"""

from __future__ import annotations

import json
import os
import random
import time
from types import TracebackType
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence

import httpx

from .exceptions import (
    OpenRAGAPIError,
    OpenRAGAuthError,
    OpenRAGConnectionError,
    OpenRAGNotFoundError,
    OpenRAGRateLimitError,
    OpenRAGServerError,
    OpenRAGValidationError,
)

__all__ = ["OpenRAGClient", "API_V1_PREFIX"]

API_V1_PREFIX = "/api/v1"

#: Status codes worth trying again — transient rate limiting and server faults.
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

_JSON = Dict[str, Any]


def _normalize_base_url(base_url: str) -> str:
    """Return ``base_url`` guaranteed to end with the ``/api/v1`` prefix."""
    trimmed = base_url.rstrip("/")
    if trimmed.endswith(API_V1_PREFIX):
        return trimmed
    return f"{trimmed}{API_V1_PREFIX}"


class OpenRAGClient:
    """Synchronous client for the OpenRAG enterprise RAG platform."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        tenant_id: Optional[str] = None,
        base_url: str = "https://api.openrag.com",
        *,
        access_token: Optional[str] = None,
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
        max_backoff: float = 30.0,
        transport: Optional[httpx.BaseTransport] = None,
        client: Optional[httpx.Client] = None,
    ) -> None:
        if not api_key and not access_token:
            raise ValueError("Either api_key or access_token must be provided")

        self.api_key = api_key
        self.access_token = access_token
        self.tenant_id = tenant_id
        self.base_url = _normalize_base_url(base_url)
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.max_backoff = max_backoff

        headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "openrag-python/0.2.0",
        }
        if api_key:
            headers["X-API-Key"] = api_key
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        if tenant_id:
            headers["X-Tenant-ID"] = tenant_id
        self.headers = headers

        self.client = client or httpx.Client(
            headers=headers, timeout=timeout, transport=transport
        )

    # ------------------------------------------------------------------
    # context manager / lifecycle
    # ------------------------------------------------------------------

    def __enter__(self) -> "OpenRAGClient":
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------------
    # transport plumbing: error mapping + retry/backoff
    # ------------------------------------------------------------------

    @staticmethod
    def _decode_body(response: httpx.Response) -> tuple[Any, str]:
        """Return ``(payload, human_message)`` for an error response."""
        try:
            payload = response.json()
        except Exception:
            text = response.text or response.reason_phrase
            return None, text
        if isinstance(payload, Mapping):
            detail = payload.get("detail", payload)
            if isinstance(detail, str):
                return payload, detail
            return payload, json.dumps(detail)
        return payload, json.dumps(payload)

    @staticmethod
    def _retry_after_seconds(response: httpx.Response) -> Optional[float]:
        raw = response.headers.get("Retry-After")
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return

        payload, message = self._decode_body(response)
        request_id = response.headers.get("X-Request-ID")
        status = response.status_code
        kwargs: _JSON = {"payload": payload, "request_id": request_id}

        if status in (401, 403):
            raise OpenRAGAuthError(status, message, **kwargs)
        if status == 404:
            raise OpenRAGNotFoundError(status, message, **kwargs)
        if status == 429:
            raise OpenRAGRateLimitError(
                status,
                message,
                retry_after=self._retry_after_seconds(response),
                **kwargs,
            )
        if status in (400, 409, 413, 422):
            raise OpenRAGValidationError(status, message, **kwargs)
        if status >= 500:
            raise OpenRAGServerError(status, message, **kwargs)
        raise OpenRAGAPIError(status, message, **kwargs)

    def _sleep_for(self, attempt: int, retry_after: Optional[float]) -> None:
        """Exponential backoff with full jitter, honouring ``Retry-After``."""
        if retry_after is not None:
            delay = min(retry_after, self.max_backoff)
        else:
            delay = min(self.backoff_factor * (2**attempt), self.max_backoff)
            delay = random.uniform(0, delay) if delay else 0.0
        if delay > 0:
            time.sleep(delay)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Any = None,
        files: Any = None,
        data: Any = None,
    ) -> httpx.Response:
        """Issue a request, retrying 429/5xx and transport errors."""
        url = f"{self.base_url}{path}"
        last_exc: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            try:
                response = self.client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    files=files,
                    data=data,
                )
            except httpx.TimeoutException as exc:
                last_exc = OpenRAGConnectionError(f"Request timed out: {exc}")
            except httpx.TransportError as exc:
                last_exc = OpenRAGConnectionError(f"Connection failed: {exc}")
            else:
                if (
                    response.status_code in RETRYABLE_STATUS_CODES
                    and attempt < self.max_retries
                ):
                    self._sleep_for(attempt, self._retry_after_seconds(response))
                    continue
                self._raise_for_status(response)
                return response

            if attempt >= self.max_retries:
                break
            self._sleep_for(attempt, None)

        assert last_exc is not None  # only reachable via the transport branches
        raise last_exc

    def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._request(method, path, **kwargs)
        if not response.content:
            return None
        return response.json()

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Escape hatch for routes the SDK does not wrap yet."""
        return self._json(method, path, **kwargs)

    # ------------------------------------------------------------------
    # Authentication — POST /auth/login, GET/PATCH /auth/me
    # ------------------------------------------------------------------

    def login(self, email: str, password: str) -> _JSON:
        """Exchange credentials for an access/refresh token pair.

        Raises :class:`OpenRAGAuthError` on bad credentials and
        :class:`OpenRAGAuthError` (403) when the account requires MFA — use
        :meth:`login_mfa` in that case.
        """
        return self._json(
            "POST", "/auth/login", json_body={"email": email, "password": password}
        )

    def login_mfa(self, email: str, password: str, mfa_code: str) -> _JSON:
        return self._json(
            "POST",
            "/auth/login/mfa",
            json_body={"email": email, "password": password, "mfa_code": mfa_code},
        )

    def refresh(self, refresh_token: str) -> _JSON:
        return self._json(
            "POST", "/auth/refresh", json_body={"refresh_token": refresh_token}
        )

    def get_me(self) -> _JSON:
        return self._json("GET", "/auth/me")

    def update_me(self, name: str) -> _JSON:
        return self._json("PATCH", "/auth/me", json_body={"name": name})

    # ------------------------------------------------------------------
    # Collections — /collections
    # ------------------------------------------------------------------

    def list_collections(self) -> List[_JSON]:
        return self._json("GET", "/collections")

    #: Backwards-compatible alias for the pre-0.2 method name.
    get_collections = list_collections

    def create_collection(
        self, name: str, description: Optional[str] = None
    ) -> _JSON:
        return self._json(
            "POST",
            "/collections",
            json_body={"name": name, "description": description},
        )

    def delete_collection(self, collection_id: str) -> _JSON:
        return self._json("DELETE", f"/collections/{collection_id}")

    # ------------------------------------------------------------------
    # Documents — /collections/{id}/documents...
    # ------------------------------------------------------------------

    def list_documents(self, collection_id: str) -> List[_JSON]:
        return self._json("GET", f"/collections/{collection_id}/documents")

    def upload_document(
        self,
        collection_id: str,
        file_path: str,
        *,
        content_type: Optional[str] = None,
    ) -> _JSON:
        """Upload a local file for asynchronous ingestion.

        The backend accepts PDF, TXT, Markdown, DOCX and PPTX up to 100 MB and
        replies with ``{"message": ..., "document_id": ...}``.
        """
        filename = os.path.basename(file_path)
        with open(file_path, "rb") as handle:
            files = {"file": (filename, handle, content_type or "application/pdf")}
            return self._json(
                "POST",
                f"/collections/{collection_id}/documents/upload",
                files=files,
            )

    def delete_document(self, collection_id: str, document_id: str) -> _JSON:
        return self._json(
            "DELETE", f"/collections/{collection_id}/documents/{document_id}"
        )

    def retry_document(self, collection_id: str, document_id: str) -> _JSON:
        """Re-queue ingestion for a document currently in ``failed`` state."""
        return self._json(
            "POST", f"/collections/{collection_id}/documents/{document_id}/retry"
        )

    # ------------------------------------------------------------------
    # Conversations & chat — /conversations, /chat/quick
    # ------------------------------------------------------------------

    def create_conversation(self, title: str = "New Conversation") -> _JSON:
        """Create a conversation.

        ``title`` is a *query* parameter on the backend route, not a body
        field — see ``chat.create_conversation``.
        """
        return self._json("POST", "/conversations", params={"title": title})

    def send_message(
        self,
        conversation_id: str,
        content: str,
        *,
        collection_id: Optional[str] = None,
        collection_ids: Optional[Sequence[str]] = None,
    ) -> Iterator[_JSON]:
        """Send a message and stream the SSE reply.

        Yields decoded event dicts. The backend emits ``{"type": "token"}``
        chunks plus optional ``correction``, ``grounding`` and ``error``
        events, terminated by ``data: [DONE]``.
        """
        if not collection_id and not collection_ids:
            raise ValueError("collection_id or collection_ids is required")
        payload = {
            "content": content,
            "collection_id": collection_id,
            "collection_ids": list(collection_ids) if collection_ids else None,
        }
        return self._stream(
            f"/conversations/{conversation_id}/messages", json_body=payload
        )

    def quick_chat(
        self,
        content: str,
        *,
        collection_id: Optional[str] = None,
        collection_ids: Optional[Sequence[str]] = None,
    ) -> Iterator[_JSON]:
        """Stateless streaming chat — nothing is persisted server-side."""
        if not collection_id and not collection_ids:
            raise ValueError("collection_id or collection_ids is required")
        payload = {
            "content": content,
            "collection_id": collection_id,
            "collection_ids": list(collection_ids) if collection_ids else None,
        }
        return self._stream("/chat/quick", json_body=payload)

    def _stream(self, path: str, *, json_body: Any) -> Iterator[_JSON]:
        """Open an SSE stream, retrying only the connection/handshake phase.

        Once bytes have started flowing a retry would duplicate generated
        tokens, so failures mid-stream propagate to the caller.
        """
        url = f"{self.base_url}{path}"
        last_exc: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            try:
                stream_cm = self.client.stream(
                    "POST",
                    url,
                    json=json_body,
                    headers={"Accept": "text/event-stream"},
                )
                with stream_cm as response:
                    if (
                        response.status_code in RETRYABLE_STATUS_CODES
                        and attempt < self.max_retries
                    ):
                        response.read()
                        self._sleep_for(attempt, self._retry_after_seconds(response))
                        continue
                    if not response.is_success:
                        response.read()
                        self._raise_for_status(response)
                    yield from _iter_sse(response.iter_lines())
                    return
            except httpx.TimeoutException as exc:
                last_exc = OpenRAGConnectionError(f"Stream timed out: {exc}")
            except httpx.TransportError as exc:
                last_exc = OpenRAGConnectionError(f"Stream connection failed: {exc}")

            if attempt >= self.max_retries:
                break
            self._sleep_for(attempt, None)

        assert last_exc is not None
        raise last_exc

    # ------------------------------------------------------------------
    # Users — /users
    # ------------------------------------------------------------------

    def list_users(self) -> List[_JSON]:
        return self._json("GET", "/users")

    def create_user(
        self,
        email: str,
        name: str,
        role: str,
        password: Optional[str] = None,
    ) -> _JSON:
        return self._json(
            "POST",
            "/users",
            json_body={
                "email": email,
                "name": name,
                "role": role,
                "password": password,
            },
        )

    # ------------------------------------------------------------------
    # API keys — /api-keys
    # ------------------------------------------------------------------

    def list_api_keys(self) -> List[_JSON]:
        return self._json("GET", "/api-keys")

    def create_api_key(
        self,
        name: str,
        permissions: Optional[Sequence[str]] = None,
        expires_at: Optional[str] = None,
    ) -> _JSON:
        """Create an API key. ``raw_key`` in the reply is shown only once."""
        return self._json(
            "POST",
            "/api-keys",
            json_body={
                "name": name,
                "permissions": list(permissions or []),
                "expires_at": expires_at,
            },
        )

    def revoke_api_key(self, key_id: str) -> _JSON:
        return self._json("DELETE", f"/api-keys/{key_id}")

    # ------------------------------------------------------------------
    # Tenant admin — /admin
    # ------------------------------------------------------------------

    def get_dashboard(self) -> _JSON:
        return self._json("GET", "/admin/dashboard")

    def get_usage(self) -> _JSON:
        return self._json("GET", "/admin/usage")

    def get_tenant_settings(self) -> _JSON:
        return self._json("GET", "/admin/settings")

    def update_tenant_settings(self, settings: Mapping[str, Any]) -> _JSON:
        return self._json("PATCH", "/admin/settings", json_body=dict(settings))

    # ------------------------------------------------------------------
    # Webhooks & evaluation
    # ------------------------------------------------------------------

    def create_webhook(
        self,
        url: str,
        events: Sequence[str],
        *,
        is_active: bool = True,
        secret: Optional[str] = None,
    ) -> _JSON:
        return self._json(
            "POST",
            "/webhooks",
            json_body={
                "url": url,
                "events": list(events),
                "is_active": is_active,
                "secret": secret,
            },
        )

    def test_webhook(self, webhook_id: str) -> _JSON:
        return self._json("POST", f"/webhooks/{webhook_id}/test")

    def run_evaluation(
        self, cases: Sequence[Mapping[str, Any]], k: int = 10
    ) -> _JSON:
        return self._json(
            "POST",
            "/evaluation/run",
            json_body={"k": k, "cases": [dict(c) for c in cases]},
        )

    def get_evaluation_metrics(self) -> _JSON:
        return self._json("GET", "/evaluation/metrics")


def _iter_sse(lines: Iterator[str]) -> Iterator[_JSON]:
    """Decode an ``text/event-stream`` body into event dicts.

    Non-JSON payloads are surfaced as ``{"type": "raw", "content": ...}`` so a
    malformed frame never aborts an otherwise healthy stream.
    """
    for line in lines:
        if not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if not data_str:
            continue
        if data_str == "[DONE]":
            return
        try:
            yield json.loads(data_str)
        except json.JSONDecodeError:
            yield {"type": "raw", "content": data_str}
