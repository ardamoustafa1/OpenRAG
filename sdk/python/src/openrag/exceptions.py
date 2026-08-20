"""Exception hierarchy for the OpenRAG Python SDK.

The backend distinguishes a handful of failure modes that callers usually want
to react to differently (re-authenticate, back off, give up), so the SDK maps
HTTP status codes onto dedicated exception types instead of leaking
``httpx.HTTPStatusError``.
"""

from __future__ import annotations

from typing import Any


class OpenRAGError(Exception):
    """Base class for every error raised by the SDK."""


class OpenRAGConnectionError(OpenRAGError):
    """Network-level failure: DNS, TCP, TLS or timeout.

    Raised only after the configured retry budget has been exhausted.
    """


class OpenRAGAPIError(OpenRAGError):
    """The API answered with a non-2xx status code."""

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        payload: Any = None,
        request_id: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.payload = payload
        self.request_id = request_id
        super().__init__(f"[{status_code}] {message}")


class OpenRAGAuthError(OpenRAGAPIError):
    """401/403 — invalid credentials, revoked token, or wrong tenant."""


class OpenRAGNotFoundError(OpenRAGAPIError):
    """404 — the collection/document/conversation does not exist."""


class OpenRAGValidationError(OpenRAGAPIError):
    """400/413/422 — the request itself was rejected as malformed."""


class OpenRAGRateLimitError(OpenRAGAPIError):
    """429 — rate limit or tenant quota exceeded.

    ``retry_after`` carries the server's ``Retry-After`` hint in seconds when
    one was supplied.
    """

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        payload: Any = None,
        request_id: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        self.retry_after = retry_after
        super().__init__(
            status_code, message, payload=payload, request_id=request_id
        )


class OpenRAGServerError(OpenRAGAPIError):
    """5xx — the platform failed to handle an otherwise valid request."""


__all__ = [
    "OpenRAGError",
    "OpenRAGConnectionError",
    "OpenRAGAPIError",
    "OpenRAGAuthError",
    "OpenRAGNotFoundError",
    "OpenRAGValidationError",
    "OpenRAGRateLimitError",
    "OpenRAGServerError",
]
