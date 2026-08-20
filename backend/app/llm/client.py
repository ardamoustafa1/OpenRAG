from typing import Any, AsyncGenerator

import httpx
import litellm
import structlog
from litellm import acompletion, aembedding

logger = structlog.get_logger()

# By connecting via LiteLLM proxy, we actually use the LiteLLM proxy URL
# as our base URL, and send standard OpenAI-formatted requests to it.
LITELLM_PROXY_URL = "http://litellm:4000"

# Note: Alternatively, we can use the LiteLLM python package directly as a router
# But since we have a dedicated litellm proxy container, we should communicate with it via httpx/OpenAI client,
# or set litellm.api_base to our proxy. We'll use the litellm package for convenience to wrap calls to the proxy.
litellm.api_base = LITELLM_PROXY_URL
litellm.api_key = (
    "sk-placeholder"  # Proxy might not need auth internally if we secure the network
)


class LLMClient:
    """
    Wrapper around LiteLLM to interact with the LLM Orchestration Proxy.
    Handles streaming, standard chats, and embeddings, injecting observability headers.
    """

    async def astream_chat(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tenant_id: str,
        user_id: str | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[str, None]:
        """Stream chat responses. Injects Langfuse metadata."""
        metadata = {"tenant_id": tenant_id, "user_id": user_id}

        try:
            response = await acompletion(
                model=model, messages=messages, stream=True, metadata=metadata, **kwargs
            )
            async for chunk in response:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as e:
            logger.error("LLM Streaming failed", error=str(e), model=model)
            raise

    async def achat(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tenant_id: str,
        user_id: str | None = None,
        **kwargs: Any,
    ) -> Any:
        """Standard chat completion request."""
        metadata = {"tenant_id": tenant_id, "user_id": user_id}
        try:
            response = await acompletion(
                model=model, messages=messages, metadata=metadata, **kwargs
            )
            return response
        except Exception as e:
            logger.error("LLM Chat failed", error=str(e), model=model)
            raise

    async def aembed(self, model: str, input_text: str, tenant_id: str) -> list[float]:
        """Generate embedding for a single string."""
        metadata = {"tenant_id": tenant_id}
        try:
            response = await aembedding(
                model=model, input=input_text, metadata=metadata
            )
            return response.data[0]["embedding"]  # type: ignore[no-any-return]
        except Exception as e:
            logger.error("LLM Embedding failed", error=str(e), model=model)
            raise

    async def aembed_batch(
        self, model: str, input_texts: list[str], tenant_id: str
    ) -> list[list[float]]:
        """Generate embeddings for a list of strings."""
        metadata = {"tenant_id": tenant_id}
        try:
            response = await aembedding(
                model=model, input=input_texts, metadata=metadata
            )
            return [data["embedding"] for data in response.data]
        except Exception as e:
            logger.error("LLM Batch Embedding failed", error=str(e), model=model)
            raise

    async def alist_models(self, timeout: float = 10.0) -> list[dict[str, Any]]:
        """
        List the models the LiteLLM proxy actually serves.

        Issues ``GET {LITELLM_PROXY_URL}/v1/models`` and returns the OpenAI-style
        ``data`` array verbatim. Raises on transport errors, non-2xx responses,
        or an unparseable body — an unreachable proxy is a real failure and must
        surface as one rather than as a hardcoded model list.
        """
        url = f"{LITELLM_PROXY_URL.rstrip('/')}/v1/models"
        headers = {}
        if litellm.api_key:
            headers["Authorization"] = f"Bearer {litellm.api_key}"

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                body = response.json()
        except Exception as e:
            logger.error("Failed to list models from LiteLLM proxy", error=str(e))
            raise

        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            logger.error("Unexpected /v1/models response shape from proxy")
            raise ValueError("LiteLLM proxy returned an unexpected /v1/models payload")

        return [entry for entry in data if isinstance(entry, dict)]


llm_client = LLMClient()
