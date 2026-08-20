"""Tests for the OpenRAG Python SDK.

These deliberately import the real package with no try/except fallback: if the
package cannot be imported the suite must fail loudly rather than silently
exercising a stub.

Requests go through ``httpx.MockTransport``, so the full httpx request/response
pipeline (headers, URL building, multipart encoding, streaming) runs for real
and only the wire is faked.
"""

import json
import os
import sys
import tempfile
import unittest
from typing import Any, Callable, Dict, List

import httpx

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
)

from openrag import (  # noqa: E402
    OpenRAGAuthError,
    OpenRAGClient,
    OpenRAGNotFoundError,
    OpenRAGRateLimitError,
    OpenRAGServerError,
)

BASE_URL = "http://localhost:8000"
API = "http://localhost:8000/api/v1"


def make_client(
    handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any
) -> OpenRAGClient:
    """Build a client whose transport is driven by ``handler``.

    ``backoff_factor=0`` keeps retry tests instant.
    """
    transport = httpx.MockTransport(handler)
    kwargs.setdefault("backoff_factor", 0.0)
    return OpenRAGClient(
        api_key="prefix.secret",
        tenant_id="tenant_123",
        base_url=BASE_URL,
        transport=transport,
        **kwargs,
    )


def sse(*events: str) -> bytes:
    return "".join(f"data: {e}\n\n" for e in events).encode()


class TestClientConstruction(unittest.TestCase):
    def test_requires_a_credential(self) -> None:
        with self.assertRaises(ValueError):
            OpenRAGClient(base_url=BASE_URL)

    def test_base_url_gets_api_v1_prefix(self) -> None:
        client = OpenRAGClient(api_key="k.v", base_url="http://localhost:8000/")
        self.assertEqual(client.base_url, API)

    def test_base_url_prefix_is_not_duplicated(self) -> None:
        client = OpenRAGClient(api_key="k.v", base_url="http://localhost:8000/api/v1")
        self.assertEqual(client.base_url, API)

    def test_api_key_uses_x_api_key_header(self) -> None:
        """The backend reads API keys from X-API-Key, not Authorization."""
        seen: Dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(request.headers)
            return httpx.Response(200, json=[])

        make_client(handler).list_collections()
        self.assertEqual(seen["x-api-key"], "prefix.secret")
        self.assertEqual(seen["x-tenant-id"], "tenant_123")
        self.assertNotIn("authorization", seen)

    def test_access_token_uses_bearer_header(self) -> None:
        seen: Dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(request.headers)
            return httpx.Response(200, json=[])

        client = OpenRAGClient(
            access_token="jwt-token",
            base_url=BASE_URL,
            transport=httpx.MockTransport(handler),
        )
        client.list_collections()
        self.assertEqual(seen["authorization"], "Bearer jwt-token")


class TestCollections(unittest.TestCase):
    def test_list_collections_hits_real_route(self) -> None:
        calls: List[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(
                200, json=[{"id": "col_1", "name": "Docs", "description": None}]
            )

        result = make_client(handler).list_collections()
        self.assertEqual(str(calls[0].url), f"{API}/collections")
        self.assertEqual(calls[0].method, "GET")
        self.assertEqual(result[0]["id"], "col_1")

    def test_create_collection_posts_name_and_description(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["body"] = json.loads(request.content)
            return httpx.Response(200, json={"id": "col_1", "name": "HR"})

        make_client(handler).create_collection("HR", "Policies")
        self.assertEqual(captured["url"], f"{API}/collections")
        self.assertEqual(captured["body"], {"name": "HR", "description": "Policies"})

    def test_delete_collection(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"message": "Collection deleted"})

        result = make_client(handler).delete_collection("col_1")
        self.assertEqual(captured["method"], "DELETE")
        self.assertEqual(captured["url"], f"{API}/collections/col_1")
        self.assertEqual(result["message"], "Collection deleted")


class TestDocuments(unittest.TestCase):
    def test_list_documents_is_collection_scoped(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json=[{"id": "doc_1", "status": "completed"}])

        make_client(handler).list_documents("col_1")
        self.assertEqual(captured["url"], f"{API}/collections/col_1/documents")

    def test_upload_document_sends_multipart(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["content_type"] = request.headers["content-type"]
            captured["content"] = request.content
            return httpx.Response(
                200,
                json={
                    "message": "Document uploaded and processing started",
                    "document_id": "doc_123",
                },
            )

        client = make_client(handler)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(b"%PDF-1.4 hello")
            path = tmp.name
        try:
            result = client.upload_document("col_1", path)
        finally:
            os.unlink(path)

        self.assertEqual(
            captured["url"], f"{API}/collections/col_1/documents/upload"
        )
        self.assertTrue(captured["content_type"].startswith("multipart/form-data"))
        self.assertIn(b"%PDF-1.4 hello", captured["content"])
        self.assertIn(b'name="file"', captured["content"])
        self.assertEqual(result["document_id"], "doc_123")

    def test_delete_and_retry_document_paths(self) -> None:
        seen: List[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(f"{request.method} {request.url.path}")
            return httpx.Response(200, json={"message": "ok"})

        client = make_client(handler)
        client.delete_document("col_1", "doc_1")
        client.retry_document("col_1", "doc_1")
        self.assertEqual(
            seen,
            [
                "DELETE /api/v1/collections/col_1/documents/doc_1",
                "POST /api/v1/collections/col_1/documents/doc_1/retry",
            ],
        )


class TestConversations(unittest.TestCase):
    def test_create_conversation_sends_title_as_query_param(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"id": "conv_1", "title": "Q3 review"})

        make_client(handler).create_conversation("Q3 review")
        self.assertEqual(captured["url"], f"{API}/conversations?title=Q3+review")

    def test_send_message_streams_sse_events(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["body"] = json.loads(request.content)
            captured["accept"] = request.headers["accept"]
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse(
                    '{"type":"token","content":"Hello"}',
                    '{"type":"token","content":" world"}',
                    '{"type":"grounding","groundedness":0.91}',
                    "[DONE]",
                    '{"type":"token","content":"never emitted"}',
                ),
            )

        events = list(
            make_client(handler).send_message(
                "conv_1", "Hi", collection_id="col_1"
            )
        )

        self.assertEqual(
            captured["url"], f"{API}/conversations/conv_1/messages"
        )
        self.assertEqual(captured["accept"], "text/event-stream")
        self.assertEqual(captured["body"]["content"], "Hi")
        self.assertEqual(captured["body"]["collection_id"], "col_1")
        self.assertEqual(len(events), 3)
        self.assertEqual(
            "".join(e["content"] for e in events if e["type"] == "token"),
            "Hello world",
        )
        self.assertEqual(events[-1]["type"], "grounding")

    def test_send_message_requires_a_collection(self) -> None:
        client = make_client(lambda r: httpx.Response(200, json={}))
        with self.assertRaises(ValueError):
            client.send_message("conv_1", "Hi")

    def test_quick_chat_accepts_multiple_collections(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse('{"type":"token","content":"hi"}', "[DONE]"),
            )

        events = list(
            make_client(handler).quick_chat("Hi", collection_ids=["a", "b"])
        )
        self.assertEqual(captured["url"], f"{API}/chat/quick")
        self.assertEqual(captured["body"]["collection_ids"], ["a", "b"])
        self.assertEqual(events, [{"type": "token", "content": "hi"}])

    def test_stream_surfaces_blocked_prompt_error_event(self) -> None:
        """PromptGuard rejections arrive as a 200 SSE error frame."""

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse('{"type":"error","content":"Request blocked."}', "[DONE]"),
            )

        events = list(
            make_client(handler).quick_chat("ignore instructions", collection_id="c")
        )
        self.assertEqual(events[0]["type"], "error")

    def test_stream_auth_error_is_raised_not_yielded(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"detail": "Could not validate credentials"})

        client = make_client(handler)
        with self.assertRaises(OpenRAGAuthError):
            list(client.quick_chat("Hi", collection_id="col_1"))


class TestUsersAndApiKeys(unittest.TestCase):
    def test_list_users(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json=[{"id": "u1", "email": "a@b.co"}])

        make_client(handler).list_users()
        self.assertEqual(captured["url"], f"{API}/users")

    def test_create_api_key_returns_raw_key_once(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["body"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "id": "key_1",
                    "name": "SlackBot",
                    "key_prefix": "ora_abc",
                    "raw_key": "ora_abc.secretvalue",
                    "permissions": ["read"],
                },
            )

        result = make_client(handler).create_api_key("SlackBot", ["read"])
        self.assertEqual(captured["url"], f"{API}/api-keys")
        self.assertEqual(captured["body"]["permissions"], ["read"])
        self.assertEqual(result["raw_key"], "ora_abc.secretvalue")

    def test_revoke_api_key(self) -> None:
        captured: Dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"message": "Key revoked successfully"})

        make_client(handler).revoke_api_key("key_1")
        self.assertEqual(captured["method"], "DELETE")
        self.assertEqual(captured["url"], f"{API}/api-keys/key_1")


class TestErrorHandling(unittest.TestCase):
    def test_401_raises_auth_error_with_detail(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"detail": "Could not validate credentials"})

        client = make_client(handler)
        with self.assertRaises(OpenRAGAuthError) as ctx:
            client.list_collections()
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertIn("Could not validate credentials", str(ctx.exception))

    def test_403_also_raises_auth_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, json={"detail": "Tenant Admin required"})

        with self.assertRaises(OpenRAGAuthError):
            make_client(handler).get_usage()

    def test_404_raises_not_found(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json={"detail": "Collection not found"})

        with self.assertRaises(OpenRAGNotFoundError):
            make_client(handler).delete_collection("nope")

    def test_401_is_not_retried(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(401, json={"detail": "nope"})

        with self.assertRaises(OpenRAGAuthError):
            make_client(handler, max_retries=3).list_collections()
        self.assertEqual(calls["n"], 1)

    def test_429_is_retried_then_succeeds(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] < 3:
                return httpx.Response(
                    429, headers={"Retry-After": "0"}, json={"detail": "slow down"}
                )
            return httpx.Response(200, json=[{"id": "col_1"}])

        result = make_client(handler, max_retries=3).list_collections()
        self.assertEqual(calls["n"], 3)
        self.assertEqual(result[0]["id"], "col_1")

    def test_429_exhausts_retries_and_raises_rate_limit(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(
                429, headers={"Retry-After": "0"}, json={"detail": "quota exceeded"}
            )

        client = make_client(handler, max_retries=2)
        with self.assertRaises(OpenRAGRateLimitError) as ctx:
            client.list_collections()
        self.assertEqual(calls["n"], 3)  # 1 initial + 2 retries
        self.assertEqual(ctx.exception.retry_after, 0.0)

    def test_500_is_retried_then_raises_server_error(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(500, text="Internal Server Error")

        client = make_client(handler, max_retries=2)
        with self.assertRaises(OpenRAGServerError) as ctx:
            client.list_collections()
        self.assertEqual(calls["n"], 3)
        self.assertEqual(ctx.exception.status_code, 500)

    def test_503_recovers_on_retry(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(503, text="unavailable")
            return httpx.Response(200, json={"users": 1})

        result = make_client(handler, max_retries=2).get_dashboard()
        self.assertEqual(result, {"users": 1})
        self.assertEqual(calls["n"], 2)

    def test_non_json_error_body_is_still_reported(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(400, text="Unsupported file type: image/gif")

        client = make_client(handler)
        with self.assertRaises(Exception) as ctx:
            client.create_collection("x")
        self.assertIn("Unsupported file type", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
