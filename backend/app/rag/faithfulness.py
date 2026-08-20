"""Faithfulness (groundedness) scoring for generated answers.

Two real implementations, no placeholders:

* ``heuristic_faithfulness`` — deterministic, offline. Reuses the token-recall
  groundedness scorer in :mod:`app.rag.citation`: the share of the answer's
  substantive sentences that are lexically supported by the retrieved context.
  Always available, needs no API key, runs in CI.

* ``llm_judge_faithfulness`` — LLM-as-a-judge. Asks the configured judge model
  what fraction of the answer's claims are entailed by the context and parses
  a float in [0, 1] out of the reply.

``score_faithfulness`` prefers the judge when ``use_llm`` is set and falls back
to the heuristic whenever the judge is unavailable or returns something
unparseable. It never invents a number: the returned :class:`FaithfulnessScore`
records which method actually produced the value.
"""

import re
from dataclasses import dataclass
from typing import Any, Sequence

import structlog

logger = structlog.get_logger()

JUDGE_SYSTEM_PROMPT = (
    "You are a strict RAG evaluation judge. You are given a CONTEXT and an "
    "ANSWER. Estimate the fraction of the ANSWER's factual claims that are "
    "directly supported (entailed) by the CONTEXT. Claims that are not "
    "supported, contradicted, or invented count against the score. "
    "Reply with ONLY a decimal number between 0 and 1. No words, no "
    "explanation, no punctuation other than the decimal point."
)

_FLOAT_RE = re.compile(r"[-+]?\d*\.?\d+")


@dataclass
class FaithfulnessScore:
    """A faithfulness value plus the method that actually produced it."""

    score: float
    method: str  # "llm_judge" | "heuristic"


def _first_float(text: str) -> float | None:
    """Extract the first parseable number from a judge reply, clamped to [0,1]."""
    match = _FLOAT_RE.search(text or "")
    if not match:
        return None
    try:
        value = float(match.group(0))
    except ValueError:
        return None
    # A judge answering "85" almost certainly means 85%.
    if 1.0 < value <= 100.0:
        value = value / 100.0
    if value < 0.0 or value > 1.0:
        return None
    return value


def heuristic_faithfulness(answer: str, contexts: Sequence[str]) -> float:
    """
    Deterministic token-recall groundedness in [0, 1].

    Delegates to :meth:`CitationService.match_sentences_to_sources`, which
    scores each substantive answer sentence against the retrieved chunks and
    returns the share that is supported.
    """
    from app.rag.citation import citation_service

    if not answer or not answer.strip():
        return 0.0
    used_chunks = [{"id": i, "text": text} for i, text in enumerate(contexts) if text]
    if not used_chunks:
        # An answer produced with no context at all cannot be grounded.
        return 0.0
    result = citation_service.match_sentences_to_sources(answer, used_chunks)
    return float(result["groundedness"])


async def llm_judge_faithfulness(
    answer: str,
    contexts: Sequence[str],
    tenant_id: str,
    model: str | None = None,
) -> float | None:
    """
    Ask the judge model to score faithfulness. Returns ``None`` (not a made-up
    number) when the call fails or the reply cannot be parsed as a score.
    """
    if not answer or not answer.strip() or not contexts:
        return None

    from app.core.config import settings
    from app.llm.client import llm_client

    judge_model = model or settings.HYDE_MODEL
    context_blob = "\n\n---\n\n".join(c for c in contexts if c)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"CONTEXT:\n{context_blob}\n\nANSWER:\n{answer}\n\nScore:",
        },
    ]

    try:
        response = await llm_client.achat(
            model=judge_model,
            messages=messages,
            tenant_id=tenant_id,
            temperature=0.0,
            max_tokens=8,
        )
        content = response.choices[0].message.content
    except Exception as e:
        logger.warning("Faithfulness LLM judge failed", error=str(e), model=judge_model)
        return None

    value = _first_float(str(content or ""))
    if value is None:
        logger.warning("Faithfulness judge returned unparseable reply", reply=content)
    return value


async def score_faithfulness(
    answer: str,
    contexts: Sequence[str],
    tenant_id: str,
    use_llm: bool = True,
    model: str | None = None,
) -> FaithfulnessScore:
    """Score one (answer, context) pair, recording how the score was obtained."""
    if use_llm:
        judged = await llm_judge_faithfulness(answer, contexts, tenant_id, model)
        if judged is not None:
            return FaithfulnessScore(score=judged, method="llm_judge")
    return FaithfulnessScore(
        score=heuristic_faithfulness(answer, contexts), method="heuristic"
    )
