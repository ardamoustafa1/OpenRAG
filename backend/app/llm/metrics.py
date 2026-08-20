"""LLM-specific Prometheus metrics.

``llm_tokens_total`` and ``gpu_memory_used_bytes`` are also declared in
:mod:`app.core.metrics`. Prometheus' default registry rejects duplicate
timeseries, so importing both modules in one process used to raise
``ValueError: Duplicated timeseries in CollectorRegistry``. They are re-exported
from the core module here instead of being redeclared, so both import paths
resolve to the same collector and either module can be imported safely.
"""

from prometheus_client import Counter, Gauge, Histogram

from app.core.metrics import gpu_memory_used_bytes, llm_tokens_total

# LLM Latency Histogram
llm_request_duration_seconds = Histogram(
    "llm_request_duration_seconds",
    "Duration of LLM requests in seconds",
    labelnames=["model", "tenant_id"],
)

# Error Counters
llm_errors_total = Counter(
    "llm_errors_total", "Total number of LLM errors", labelnames=["model", "error_type"]
)

# Queue Depth Gauge
llm_queue_depth = Gauge(
    "llm_queue_depth",
    "Current number of pending LLM requests in the queue",
    labelnames=["model"],
)

__all__ = [
    "llm_request_duration_seconds",
    "llm_tokens_total",
    "llm_errors_total",
    "llm_queue_depth",
    "gpu_memory_used_bytes",
]
