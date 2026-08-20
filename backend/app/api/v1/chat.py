import asyncio
import json
import uuid
from typing import Any, AsyncGenerator

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.core.config import settings
from app.core.db import get_db_session, tenant_session
from app.core.dependencies import get_current_tenant, get_current_user
from app.core.rate_limit import limiter
from app.llm.agent import agent_service
from app.llm.token_counter import token_counter
from app.models.chat import Conversation, Message
from app.models.log import AuditLog
from app.models.tenant import Tenant
from app.models.user import User
from app.rag.citation import citation_service
from app.rag.conversation_memory import conversation_memory
from app.rag.corrective import corrective_retriever
from app.rag.generation import generation_service
from app.security.prompt_guard import PromptGuard
from app.services.quota_manager import quota_manager
from app.services.webhook_dispatcher import webhook_dispatcher
from app.tools.base import KnowledgeSearchTool

logger = structlog.get_logger()

# When Corrective RAG flags low retrieval confidence, the generator is told to
# abstain instead of guessing — the on-prem guarantee is only worth anything
# if the assistant admits when the documents don't cover the question.
_ABSTAIN_GUIDANCE = (
    "The retrieved context is weak and may not contain the answer. If it does "
    "not clearly answer the question, say you could not find the information in "
    "the documents. Do not guess."
)


def _blocked_response(reason: str | None) -> EventSourceResponse:
    """A minimal SSE stream carrying just an error + done marker, used when
    PromptGuard rejects a query before any retrieval/generation cost is spent."""

    async def generator() -> AsyncGenerator[Any, None]:
        payload = {"type": "error", "content": reason or "Request blocked."}
        yield f"data: {json.dumps(payload)}\n\n"
        yield "data: [DONE]\n\n"

    return EventSourceResponse(generator())


async def _save_assistant_turn(
    tenant: Tenant,
    conv: Conversation,
    full_response: str,
    sources: list[dict[str, Any]],
    model_to_use: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> None:
    """Persists the assistant's reply, records quota usage, and fires the
    chat.completed webhook. Shared by both the standard RAG turn and the
    agentic-mode turn so the two paths can't drift out of sync."""
    async with tenant_session(tenant.id) as local_db:
        assistant_msg = Message(
            tenant_id=tenant.id,
            conversation_id=conv.id,
            role="assistant",
            content=full_response,
            source_chunks=sources,
            model_id=model_to_use,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )
        local_db.add(assistant_msg)
        await local_db.commit()
        message_id = assistant_msg.id

    await quota_manager.record_usage(
        str(tenant.id), "tokens", prompt_tokens + completion_tokens, enforce=False
    )
    await webhook_dispatcher.dispatch_event(
        str(tenant.id),
        "chat.completed",
        {
            "conversation_id": str(conv.id),
            "message_id": str(message_id),
            "total_tokens": prompt_tokens + completion_tokens,
        },
    )


async def _log_blocked_prompt(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID | None,
    resource_id: uuid.UUID,
    reason: str | None,
) -> None:
    from app.core.db import async_session_factory

    async with async_session_factory() as local_db:
        local_db.add(
            AuditLog(
                tenant_id=tenant_id,
                user_id=user_id,
                action="blocked_prompt_injection",
                resource_type="conversation",
                resource_id=resource_id,
                new_value={"reason": reason},
            )
        )
        await local_db.commit()


class SendMessageRequest(BaseModel):
    content: str
    collection_id: str | None = None
    collection_ids: list[str] | None = None
    # Opt-in: routes the turn through the ReAct agentic loop (tool use —
    # currently a calculator and an on-demand knowledge-base search) instead
    # of the standard single-pass RAG pipeline. Off by default: agentic mode
    # is slower (multiple LLM round-trips) and its behavior is less
    # predictable than the deterministic CRAG pipeline, so callers opt in
    # per-turn rather than it silently replacing the default chat path.
    agent_mode: bool = False


# Imports moved to top

router = APIRouter(tags=["Chat"])


@router.post("/conversations")
async def create_conversation(
    title: str = "New Conversation",
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    user: User = Depends(get_current_user),
) -> Any:
    conv = Conversation(tenant_id=tenant.id, user_id=user.id, title=title)
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv


@router.post("/conversations/{conversation_id}/messages")
@limiter.limit("20/minute")
async def send_message(
    conversation_id: uuid.UUID,
    payload: SendMessageRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    tenant: Tenant = Depends(get_current_tenant),
    user: User = Depends(get_current_user),
) -> EventSourceResponse:
    """
    Sends a message to a conversation and streams the SSE response.
    Includes full RAG pipeline execution.
    """
    # 1. Verify Conversation
    stmt = select(Conversation).where(
        Conversation.id == conversation_id, Conversation.tenant_id == tenant.id
    )
    conv = (await db.execute(stmt)).scalars().first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # 1b. Prompt-injection / jailbreak gate — reject before spending any
    # retrieval or LLM cost, and leave an audit trail of the attempt.
    scan = await PromptGuard.scan_user_input(
        payload.content, tenant_settings=tenant.settings, tenant_id=str(tenant.id)
    )
    if not scan.is_safe:
        await _log_blocked_prompt(tenant.id, user.id, conv.id, scan.reason)
        return _blocked_response(scan.reason)

    # 1c. Enforce the tenant's monthly token quota before spending any
    # retrieval/generation cost. Raises HTTPException(429) if exceeded.
    await quota_manager.check_quota(str(tenant.id), "tokens")

    if not payload.collection_id and not payload.collection_ids:
        raise HTTPException(
            status_code=400,
            detail="collection_id or collection_ids is required",
        )

    # 2. Save User Message
    user_msg = Message(
        tenant_id=tenant.id,
        conversation_id=conv.id,
        user_id=user.id,
        role="user",
        content=payload.content,
    )
    db.add(user_msg)
    await db.commit()

    # 3. Retrieve Chat History
    msg_stmt = (
        select(Message)
        .where(Message.conversation_id == conv.id)
        .order_by(Message.created_at.asc())
    )
    history = (await db.execute(msg_stmt)).scalars().all()

    messages = [{"role": m.role, "content": m.content} for m in history]

    # 4. Truncate context if too long. Messages that age out are folded into
    # a running summary rather than silently lost — see conversation_memory.
    truncated = token_counter.truncate_context(messages, max_tokens=3000)
    if settings.RAG_CONVERSATION_SUMMARY_ENABLED:
        dropped = conversation_memory.split_for_budget(messages, truncated)
        if dropped:
            conv.summary = await conversation_memory.update_summary(
                conv.summary, dropped, str(tenant.id)
            )
            await db.commit()
    messages = conversation_memory.inject_summary(truncated, conv.summary)

    async def _agent_turn() -> AsyncGenerator[str, None]:
        """Agentic-mode turn: the model drives tool use (calculator, an
        on-demand knowledge-base search) via a ReAct loop instead of the
        single-pass CRAG pipeline. Same SSE token/[DONE] framing as the
        standard path, so the frontend needs no branching logic."""
        model_to_use = tenant.settings.get("default_model", "qwen2.5-72b")
        search_tool = KnowledgeSearchTool(
            tenant_id=str(tenant.id),
            collection_id=payload.collection_id,
            collection_ids=payload.collection_ids,
        )

        full_response = ""
        async for chunk in agent_service.run_agent_loop(
            model=model_to_use,
            messages=messages,
            tenant_settings=tenant.settings,
            session_id=f"{tenant.id}:{conv.id}",
            extra_tools=[search_tool],
        ):
            if chunk.startswith("data: "):
                data_str = chunk[6:].strip()
                if data_str != "[DONE]":
                    try:
                        data_obj = json.loads(data_str)
                        if data_obj.get("type") == "token":
                            full_response += data_obj.get("content", "")
                    except Exception:
                        pass
            yield chunk

        if full_response:
            await _save_assistant_turn(
                tenant,
                conv,
                full_response,
                sources=[],
                model_to_use=model_to_use,
                prompt_tokens=token_counter.count_message_tokens(messages),
                completion_tokens=token_counter.count_tokens(full_response),
            )

    async def sse_generator() -> AsyncGenerator[Any, None]:
        # Pipeline execution inside the generator
        try:
            if payload.agent_mode:
                async for chunk in _agent_turn():
                    yield chunk
                return

            # A–D. Corrective RAG: retrieve + rerank + graph-expand + grade,
            # rewriting the query and retrying once if retrieval is weak.
            # RLS is fail-closed, so a session opened outside the request
            # dependency must be bound to the tenant explicitly.
            async with tenant_session(tenant.id) as pipeline_db:
                outcome = await corrective_retriever.run(
                    query=payload.content,
                    tenant_id=str(tenant.id),
                    collection_id=payload.collection_id,
                    collection_ids=payload.collection_ids,
                    db=pipeline_db,
                )
            used_chunks = outcome.used_chunks
            context_str = outcome.context_str
            sources = outcome.sources

            # Surface what the corrective loop did (transparency for the UI)
            if outcome.actions:
                correction_payload = {
                    "type": "correction",
                    "actions": outcome.actions,
                    "confidence": outcome.confidence,
                }
                yield f"data: {json.dumps(correction_payload)}\n\n"

            # E. Stream Generation
            model_to_use = tenant.settings.get("default_model", "qwen2.5-72b")

            # Accumulate tokens for DB persistence after stream completes
            full_response = ""

            generator = generation_service.stream_chat(
                model=model_to_use,
                messages=messages,
                context_string=context_str,
                tenant_settings=tenant.settings,
                tenant_id=str(tenant.id),
                sources=sources,
                guidance=_ABSTAIN_GUIDANCE if outcome.abstain else None,
            )

            async for chunk in generator:
                if chunk.startswith("data: "):
                    data_str = chunk[6:].strip()
                    if data_str == "[DONE]":
                        # Grounding check: how much of the answer is actually
                        # supported by the retrieved context?
                        if full_response and used_chunks:
                            grounding = citation_service.match_sentences_to_sources(
                                full_response, used_chunks
                            )
                            grounding_payload = {
                                "type": "grounding",
                                "groundedness": grounding["groundedness"],
                                "citations": grounding["citations"],
                            }
                            yield f"data: {json.dumps(grounding_payload)}\n\n"
                    else:
                        try:
                            data_obj = json.loads(data_str)
                            # Generation service emits {"type": "token", "content": ...}
                            if data_obj.get("type") == "token":
                                full_response += data_obj.get("content", "")
                        except Exception:
                            pass
                yield chunk

            # Save assistant response to DB in a new session
            if full_response:
                prompt_tokens = token_counter.count_message_tokens(
                    messages
                ) + token_counter.count_tokens(context_str)
                completion_tokens = token_counter.count_tokens(full_response)
                await _save_assistant_turn(
                    tenant,
                    conv,
                    full_response,
                    sources,
                    model_to_use,
                    prompt_tokens,
                    completion_tokens,
                )

        except asyncio.CancelledError:
            # Client disconnected
            pass

    return EventSourceResponse(sse_generator())


@router.post("/chat/quick")
async def quick_chat(
    payload: SendMessageRequest,
    request: Request,
    tenant: Tenant = Depends(get_current_tenant),
    user: User = Depends(get_current_user),
) -> EventSourceResponse:
    """Stateless chat completion without saving to DB."""
    scan = await PromptGuard.scan_user_input(
        payload.content, tenant_settings=tenant.settings, tenant_id=str(tenant.id)
    )
    if not scan.is_safe:
        await _log_blocked_prompt(tenant.id, user.id, uuid.uuid4(), scan.reason)
        return _blocked_response(scan.reason)

    await quota_manager.check_quota(str(tenant.id), "tokens")

    if not payload.collection_id and not payload.collection_ids:
        raise HTTPException(
            status_code=400,
            detail="collection_id or collection_ids is required",
        )

    async def sse_generator() -> AsyncGenerator[Any, None]:
        async with tenant_session(tenant.id) as pipeline_db:
            outcome = await corrective_retriever.run(
                query=payload.content,
                tenant_id=str(tenant.id),
                collection_id=payload.collection_id,
                collection_ids=payload.collection_ids,
                db=pipeline_db,
            )
        context_str = outcome.context_str
        sources = outcome.sources
        query_messages = [{"role": "user", "content": payload.content}]

        if outcome.actions:
            yield (
                "data: "
                + json.dumps(
                    {
                        "type": "correction",
                        "actions": outcome.actions,
                        "confidence": outcome.confidence,
                    }
                )
                + "\n\n"
            )

        generator = generation_service.stream_chat(
            model=tenant.settings.get("default_model", "qwen2.5-72b"),
            messages=query_messages,
            context_string=context_str,
            tenant_settings=tenant.settings,
            tenant_id=str(tenant.id),
            sources=sources,
            guidance=_ABSTAIN_GUIDANCE if outcome.abstain else None,
        )

        full_response = ""
        async for chunk in generator:
            if chunk.startswith("data: "):
                data_str = chunk[6:].strip()
                if data_str != "[DONE]":
                    try:
                        data_obj = json.loads(data_str)
                        if data_obj.get("type") == "token":
                            full_response += data_obj.get("content", "")
                    except Exception:
                        pass
            yield chunk

        if full_response:
            prompt_tokens = token_counter.count_message_tokens(
                query_messages
            ) + token_counter.count_tokens(context_str)
            completion_tokens = token_counter.count_tokens(full_response)
            await quota_manager.record_usage(
                str(tenant.id),
                "tokens",
                prompt_tokens + completion_tokens,
                enforce=False,
            )

    return EventSourceResponse(sse_generator())
