import pytest

from app.rag.evaluation import (
    evaluate_retrieval,
    hit_rate_at_k,
    ndcg_at_k,
    reciprocal_rank,
)


def test_hit_rate():
    assert hit_rate_at_k(["a", "b", "c"], {"c"}, k=3) == 1.0
    assert hit_rate_at_k(["a", "b", "c"], {"c"}, k=2) == 0.0
    assert hit_rate_at_k(["a"], set(), k=5) == 0.0


def test_reciprocal_rank():
    assert reciprocal_rank(["x", "a", "b"], {"a"}) == 0.5
    assert reciprocal_rank(["a"], {"a"}) == 1.0
    assert reciprocal_rank(["x", "y"], {"a"}) == 0.0


def test_ndcg_perfect_ranking():
    assert ndcg_at_k(["a", "b"], {"a", "b"}, k=2) == pytest.approx(1.0)


def test_ndcg_penalizes_late_hits():
    early = ndcg_at_k(["a", "x", "y"], {"a"}, k=3)
    late = ndcg_at_k(["x", "y", "a"], {"a"}, k=3)
    assert early > late > 0.0


def test_evaluate_retrieval_aggregates():
    cases = [
        (["a", "b"], {"a"}),  # perfect
        (["x", "a"], {"a"}),  # rank 2
    ]
    report = evaluate_retrieval(cases, k=2)
    assert report.hit_rate == 1.0
    assert report.mrr == pytest.approx(0.75)
    assert report.num_queries == 2


def test_evaluate_retrieval_rejects_empty():
    with pytest.raises(ValueError):
        evaluate_retrieval([])
