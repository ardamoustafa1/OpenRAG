from typing import Any, Dict, List

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.dependencies import get_current_user
from app.models.user import User
from app.rag.evaluation import evaluate_retrieval
from app.rag.evaluation_store import EvaluationRun, evaluation_store
from app.rag.faithfulness import score_faithfulness

logger = structlog.get_logger()

router = APIRouter(prefix="/evaluation", tags=["Evaluation"])


class TestCase(BaseModel):
    query: str
    ranked_ids: List[str]
    relevant_ids: List[str]
    # Optional generation-side fields. When both are supplied the case also
    # contributes to the faithfulness score; otherwise only retrieval metrics
    # are computed for it.
    answer: str | None = Field(
        default=None, description="Generated answer to score for faithfulness"
    )
    contexts: List[str] = Field(
        default_factory=list,
        description="Retrieved context passages the answer was generated from",
    )


class RunEvaluationRequest(BaseModel):
    k: int = Field(default=10, ge=1, le=100)
    cases: List[TestCase]
    use_llm_judge: bool = Field(
        default=True,
        description=(
            "Use the LLM-as-a-judge faithfulness scorer. When disabled (or when "
            "the judge is unreachable) the deterministic token-recall "
            "groundedness heuristic is used instead."
        ),
    )


class EvaluationResponse(BaseModel):
    """
    All metric fields are nullable on purpose: a metric that was not measured
    is reported as ``null``, never as a stand-in constant.
    """

    hit_rate: float | None = None
    mrr: float | None = None
    ndcg: float | None = None
    k: int | None = None
    num_queries: int = 0
    faithfulness_score: float | None = None
    faithfulness_method: str | None = None
    context_precision: float | None = None
    context_recall: float | None = None
    num_runs: int = 0
    last_run_at: float | None = None
    status: str = "ok"
    detail: str | None = None


async def _compute_faithfulness(
    cases: List[TestCase], tenant_id: str, use_llm_judge: bool
) -> tuple[float | None, str | None]:
    """
    Average faithfulness across every case that carries both an answer and its
    contexts. Returns ``(None, None)`` when no case is scorable.
    """
    scorable = [c for c in cases if c.answer and c.contexts]
    if not scorable:
        return None, None

    scores: list[float] = []
    methods: set[str] = set()
    for case in scorable:
        result = await score_faithfulness(
            answer=case.answer or "",
            contexts=case.contexts,
            tenant_id=tenant_id,
            use_llm=use_llm_judge,
        )
        scores.append(result.score)
        methods.add(result.method)

    if not scores:
        return None, None

    # "mixed" when some cases fell back from the judge to the heuristic.
    method = methods.pop() if len(methods) == 1 else "mixed"
    return sum(scores) / len(scores), method


@router.post("/run", response_model=EvaluationResponse)
async def run_evaluation(
    payload: RunEvaluationRequest,
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Run RAG evaluation metrics against a suite of query test cases."""
    if not payload.cases:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "At least one test case is required. An evaluation with no "
                "cases has no measurable result."
            ),
        )

    tenant_id = str(current_user.tenant_id)

    try:
        cases_tuples = [(c.ranked_ids, set(c.relevant_ids)) for c in payload.cases]
        report = evaluate_retrieval(cases_tuples, k=payload.k)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Evaluation failed: {str(e)}",
        ) from e

    faithfulness, method = await _compute_faithfulness(
        payload.cases, tenant_id, payload.use_llm_judge
    )

    run = EvaluationRun(
        hit_rate=round(report.hit_rate, 4),
        mrr=round(report.mrr, 4),
        ndcg=round(report.ndcg, 4),
        context_precision=round(report.context_precision, 4),
        context_recall=round(report.context_recall, 4),
        k=report.k,
        num_queries=report.num_queries,
        faithfulness_score=round(faithfulness, 4) if faithfulness is not None else None,
        faithfulness_method=method,
    )

    await evaluation_store.record_run(tenant_id, run)

    return {
        "hit_rate": run.hit_rate,
        "mrr": run.mrr,
        "ndcg": run.ndcg,
        "k": run.k,
        "num_queries": run.num_queries,
        "faithfulness_score": run.faithfulness_score,
        "faithfulness_method": run.faithfulness_method,
        "context_precision": run.context_precision,
        "context_recall": run.context_recall,
        "num_runs": 1,
        "last_run_at": run.created_at,
        "status": "ok",
        "detail": (
            None
            if run.faithfulness_score is not None
            else (
                "Faithfulness not measured: no test case supplied both an "
                "answer and its retrieval contexts."
            )
        ),
    }


@router.get("/metrics", response_model=EvaluationResponse)
async def get_latest_metrics(
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Aggregated RAG metrics for the tenant dashboard, averaged over this
    tenant's recorded evaluation runs.

    A tenant that has never run an evaluation gets nulls and ``num_queries: 0``
    — not a fabricated baseline.
    """
    tenant_id = str(current_user.tenant_id)
    aggregated = await evaluation_store.aggregate(tenant_id)

    if aggregated is None:
        return {
            "hit_rate": None,
            "mrr": None,
            "ndcg": None,
            "k": None,
            "num_queries": 0,
            "faithfulness_score": None,
            "faithfulness_method": None,
            "context_precision": None,
            "context_recall": None,
            "num_runs": 0,
            "last_run_at": None,
            "status": "no_data",
            "detail": (
                "No evaluation runs recorded for this tenant yet. "
                "POST /evaluation/run with a golden test set to populate this "
                "dashboard."
            ),
        }

    return {
        "hit_rate": round(aggregated.hit_rate, 4),
        "mrr": round(aggregated.mrr, 4),
        "ndcg": round(aggregated.ndcg, 4),
        "k": aggregated.k,
        "num_queries": aggregated.num_queries,
        "faithfulness_score": (
            round(aggregated.faithfulness_score, 4)
            if aggregated.faithfulness_score is not None
            else None
        ),
        "faithfulness_method": None,
        "context_precision": round(aggregated.context_precision, 4),
        "context_recall": round(aggregated.context_recall, 4),
        "num_runs": aggregated.num_runs,
        "last_run_at": aggregated.last_run_at,
        "status": "ok",
        "detail": None,
    }
