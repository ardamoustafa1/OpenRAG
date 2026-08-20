"""Tests for the Prometheus metric definitions.

These guard the metric *contract* — names and label sets are consumed by
dashboards and alert rules, so an accidental rename or dropped label is a
breaking change that should fail CI rather than silently blank a dashboard.
"""

import pytest
from prometheus_client import REGISTRY

from app.core import metrics as core_metrics
from app.llm import metrics as llm_metrics


def _labels(metric):
    return set(metric._labelnames)


# ─── app/core/metrics.py ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "metric,expected",
    [
        ("http_requests_total", {"method", "endpoint", "status", "tenant_id"}),
        ("http_request_duration", {"method", "endpoint", "tenant_id"}),
        ("llm_requests_total", {"model", "tenant_id", "status"}),
        ("llm_tokens_total", {"model", "tenant_id", "type"}),
        ("llm_latency_seconds", {"model", "tenant_id"}),
        ("llm_cache_hits_total", {"tenant_id"}),
        ("rag_retrieval_duration", {"tenant_id"}),
        ("rag_rerank_duration", {"tenant_id"}),
        ("rag_no_answer_total", {"tenant_id"}),
        ("rag_avg_retrieval_score", {"tenant_id"}),
        ("documents_processed_total", {"tenant_id", "status"}),
        ("document_processing_duration", {"tenant_id"}),
        ("document_chunks_total", {"tenant_id"}),
        ("active_conversations", {"tenant_id"}),
        ("celery_queue_depth", {"queue_name"}),
        ("gpu_memory_used_bytes", {"device"}),
        ("gpu_utilization_percent", {"device"}),
    ],
)
def test_core_metric_label_contract(metric, expected):
    assert _labels(getattr(core_metrics, metric)) == expected


def test_every_tenant_scoped_metric_carries_tenant_id():
    """Multi-tenant billing/observability depends on this label being present."""
    tenant_scoped = [
        core_metrics.llm_requests_total,
        core_metrics.llm_tokens_total,
        core_metrics.rag_no_answer_total,
        core_metrics.documents_processed_total,
    ]
    for metric in tenant_scoped:
        assert "tenant_id" in _labels(metric)


def test_counter_increments_per_label_set():
    counter = core_metrics.rag_no_answer_total
    before = counter.labels(tenant_id="metrics-test")._value.get()
    counter.labels(tenant_id="metrics-test").inc()
    assert counter.labels(tenant_id="metrics-test")._value.get() == before + 1


def test_gauge_set_and_read():
    gauge = core_metrics.document_chunks_total
    gauge.labels(tenant_id="metrics-test").set(42)
    assert gauge.labels(tenant_id="metrics-test")._value.get() == 42


def test_histogram_observes_into_configured_buckets():
    hist = core_metrics.http_request_duration.labels(
        method="GET", endpoint="/x", tenant_id="metrics-test"
    )
    hist.observe(0.03)
    hist.observe(3.0)
    assert hist._sum.get() == pytest.approx(3.03)


def test_http_duration_buckets_cover_sub_millisecond_to_multi_second():
    buckets = core_metrics.http_request_duration._upper_bounds
    assert min(buckets) <= 0.005
    assert 5 in buckets


def test_metrics_are_registered_in_the_default_registry():
    names = set(REGISTRY._names_to_collectors)
    assert "http_requests_total" in names
    assert "rag_no_answer_total" in names


# ─── app/llm/metrics.py ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "metric,expected",
    [
        ("llm_request_duration_seconds", {"model", "tenant_id"}),
        ("llm_tokens_total", {"model", "tenant_id", "type"}),
        ("llm_errors_total", {"model", "error_type"}),
        ("llm_queue_depth", {"model"}),
        ("gpu_memory_used_bytes", {"device"}),
    ],
)
def test_llm_metric_label_contract(metric, expected):
    assert _labels(getattr(llm_metrics, metric)) == expected


def test_llm_error_counter_separates_error_types():
    counter = llm_metrics.llm_errors_total
    counter.labels(model="m", error_type="timeout").inc()
    counter.labels(model="m", error_type="rate_limit").inc(2)
    assert counter.labels(model="m", error_type="timeout")._value.get() == 1
    assert counter.labels(model="m", error_type="rate_limit")._value.get() == 2


def test_llm_queue_depth_tracks_up_and_down():
    gauge = llm_metrics.llm_queue_depth.labels(model="queue-test")
    gauge.set(0)
    gauge.inc(3)
    gauge.dec()
    assert gauge._value.get() == 2


def test_shared_metrics_are_the_same_collector_not_duplicates():
    """
    Regression: both modules used to declare `llm_tokens_total` and
    `gpu_memory_used_bytes`, so importing both raised
    `Duplicated timeseries in CollectorRegistry`.
    """
    assert llm_metrics.llm_tokens_total is core_metrics.llm_tokens_total
    assert llm_metrics.gpu_memory_used_bytes is core_metrics.gpu_memory_used_bytes


def test_both_metric_modules_can_be_imported_together():
    import importlib

    importlib.import_module("app.core.metrics")
    importlib.import_module("app.llm.metrics")  # must not raise


def test_token_counter_distinguishes_prompt_and_completion():
    counter = llm_metrics.llm_tokens_total
    counter.labels(model="m", tenant_id="t", type="prompt").inc(10)
    counter.labels(model="m", tenant_id="t", type="completion").inc(5)
    assert counter.labels(model="m", tenant_id="t", type="prompt")._value.get() == 10
    assert counter.labels(model="m", tenant_id="t", type="completion")._value.get() == 5
