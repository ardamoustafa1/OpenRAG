import json
import re
from typing import Any, AsyncGenerator

import structlog

from app.llm.client import llm_client
from app.rag.prompt_manager import prompt_manager
from app.security.prompt_guard import PromptGuard

logger = structlog.get_logger()

# Tokens are buffered until a sentence boundary or this many characters
# accumulate, then run through PromptGuard.sanitize_output as one unit.
# PII/secret patterns (email, phone, IBAN, "sk-...") are almost always well
# under this width, so buffering catches patterns split across model tokens
# while keeping the perceived streaming latency imperceptible.
_STREAM_FLUSH_CHARS = 40
_SENTENCE_BOUNDARY_RE = re.compile(r"[.!?\n]")

PLATFORM_BASE_PROMPT = """
You are a secure Enterprise AI Assistant.
Rules:
1. ONLY answer using the provided context.
2. If the context does not contain the answer, say exactly: "I could not find information on this topic in my documents." Do NOT use outside knowledge.
3. For every claim you make, you MUST cite the source inline like this: [Source: Document Name, Section: Section].
4. Interpret the context to help the user, but NEVER hallucinate or invent information.
"""


class GenerationService:
    """
    Handles prompt construction and SSE streaming for chat responses.
    """

    def build_system_prompt(self, tenant_settings: dict[str, Any]) -> str:
        tenant_prompt = tenant_settings.get("system_prompt", "")
        return prompt_manager.build_system_prompt(PLATFORM_BASE_PROMPT, tenant_prompt)

    async def stream_chat(
        self,
        model: str,
        messages: list[dict[str, Any]],
        context_string: str,
        tenant_settings: dict[str, Any],
        tenant_id: str,
        sources: list[dict[str, Any]],
        guidance: str | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Generates Server-Sent Events (SSE) stream.
        Yields JSON strings formatted as SSE data.

        `guidance` is an optional extra instruction injected into the system
        prompt — Corrective RAG uses it to tell the model to abstain when
        retrieval confidence was too low to answer safely.
        """
        # 1. Prepare system prompt
        system_content = self.build_system_prompt(tenant_settings)
        if guidance:
            system_content += f"\n\nIMPORTANT: {guidance}"
        if context_string:
            system_content += f"\n\nCONTEXT:\n{context_string}"

        # 2. Inject system prompt at the beginning
        final_messages = [{"role": "system", "content": system_content}] + messages

        # 3. Stream from LLM, buffering output through PromptGuard before
        # it ever reaches the client or gets persisted (defense in depth:
        # catches PII/secrets the model reproduced, split across tokens)
        try:
            generator = llm_client.astream_chat(
                model=model, messages=final_messages, tenant_id=tenant_id
            )

            buffer = ""
            async for chunk_text in generator:
                buffer += chunk_text
                if (
                    _SENTENCE_BOUNDARY_RE.search(chunk_text)
                    or len(buffer) >= _STREAM_FLUSH_CHARS
                ):
                    payload = {
                        "type": "token",
                        "content": PromptGuard.sanitize_output(buffer),
                    }
                    yield f"data: {json.dumps(payload)}\n\n"
                    buffer = ""

            if buffer:
                payload = {
                    "type": "token",
                    "content": PromptGuard.sanitize_output(buffer),
                }
                yield f"data: {json.dumps(payload)}\n\n"

            # 4. Stream sources at the end
            sources_payload = {"type": "sources", "sources": sources}
            yield f"data: {json.dumps(sources_payload)}\n\n"

            # 5. Done marker
            yield "data: [DONE]\n\n"

        except Exception as e:
            logger.error("Error during SSE stream generation", error=str(e))
            yield f"data: {json.dumps({'type': 'error', 'content': 'Generation failed.'})}\n\n"
            yield "data: [DONE]\n\n"


generation_service = GenerationService()
