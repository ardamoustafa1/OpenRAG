"""Long-term conversation memory.

`token_counter.truncate_context` keeps a chat request inside its token
budget by dropping the oldest turns once history grows too long — correct
for the LLM call, but it means the conversation quietly forgets anything
before that cutoff. This module folds the messages that would otherwise be
dropped into a single running summary (`Conversation.summary`), updated with
one cheap LLM call whenever the window advances, so long conversations keep
their earlier context instead of losing it outright.
"""

from typing import Any

import structlog

from app.core.config import settings
from app.llm.client import llm_client

logger = structlog.get_logger()

_SUMMARY_PROMPT = """You maintain a running summary of an ongoing conversation \
so earlier context isn't lost once the raw transcript is too long to keep in \
full. Update the summary below to also cover the new turns, staying under \
{max_chars} characters. Keep it factual and dense — names, decisions, \
preferences, and open questions matter; conversational filler doesn't.

Existing summary (empty if this is the first update):
{existing_summary}

New turns to fold in:
{new_turns}

Updated summary:"""


def _format_turns(messages: list[dict[str, Any]]) -> str:
    lines = []
    for m in messages:
        role = m.get("role", "user")
        content = str(m.get("content", "")).strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


class ConversationMemory:
    async def update_summary(
        self,
        existing_summary: str | None,
        dropped_messages: list[dict[str, Any]],
        tenant_id: str,
    ) -> str | None:
        """
        Returns an updated summary folding `dropped_messages` into
        `existing_summary`, or `existing_summary` unchanged if there's
        nothing new to fold in or the summarization call fails — a stale
        summary is safer than losing the running one to a transient error.
        """
        if not dropped_messages:
            return existing_summary

        try:
            prompt = _SUMMARY_PROMPT.format(
                max_chars=settings.RAG_CONVERSATION_SUMMARY_MAX_CHARS,
                existing_summary=existing_summary or "(none yet)",
                new_turns=_format_turns(dropped_messages),
            )
            response = await llm_client.achat(
                model=settings.RAG_CONVERSATION_SUMMARY_MODEL,
                messages=[{"role": "user", "content": prompt}],
                tenant_id=tenant_id,
                temperature=0.0,
                max_tokens=400,
            )
            content = (response.choices[0].message.content or "").strip()
            return content or existing_summary
        except Exception as e:
            logger.warning(
                "Conversation summarization failed — keeping prior summary",
                error=str(e),
            )
            return existing_summary

    def split_for_budget(
        self,
        messages: list[dict[str, Any]],
        kept_messages: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """
        Given the full history and the subset `truncate_context` decided to
        keep, returns the messages that were dropped (order preserved) —
        the ones `update_summary` needs to fold in.
        """
        kept_ids = {id(m) for m in kept_messages}
        return [m for m in messages if id(m) not in kept_ids]

    def inject_summary(
        self, messages: list[dict[str, Any]], summary: str | None
    ) -> list[dict[str, Any]]:
        """Prepends the running summary as its own system message, right
        after any existing system prompt, so the model sees it as
        background context rather than part of the literal transcript."""
        if not summary:
            return messages

        summary_msg = {
            "role": "system",
            "content": f"Summary of earlier conversation:\n{summary}",
        }
        if messages and messages[0].get("role") == "system":
            return [messages[0], summary_msg, *messages[1:]]
        return [summary_msg, *messages]


conversation_memory = ConversationMemory()
