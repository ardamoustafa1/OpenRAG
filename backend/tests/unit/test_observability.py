"""Tests for the Langfuse tracing wrapper."""

from unittest.mock import MagicMock, patch

import pytest

from app.core.observability import AIObserver, ai_observer


def _observer_with(langfuse):
    obs = AIObserver.__new__(AIObserver)  # skip __init__/Langfuse construction
    obs.langfuse = langfuse
    return obs


# ─── Construction ──────────────────────────────────────────────────────────────


def test_init_disables_tracing_when_langfuse_unavailable():
    with patch("app.core.observability.Langfuse", side_effect=RuntimeError("no creds")):
        obs = AIObserver()
    assert obs.langfuse is None


def test_init_stores_client_when_langfuse_available():
    with patch("app.core.observability.Langfuse", return_value="client"):
        obs = AIObserver()
    assert obs.langfuse == "client"


def test_module_exposes_singleton():
    assert isinstance(ai_observer, AIObserver)


# ─── Offline (dummy) path ──────────────────────────────────────────────────────


def test_trace_yields_dummy_when_disabled():
    obs = _observer_with(None)
    with obs.trace_rag_pipeline("t", "u", "c", "query") as trace:
        trace.update(input="anything")  # must be a no-op, not an error
        with trace.span(name="retrieval") as span:
            span.update(output="x")
            span.end()


def test_record_feedback_is_noop_when_disabled():
    obs = _observer_with(None)
    obs.record_feedback("trace-1", 1.0)  # must not raise


# ─── Live path ─────────────────────────────────────────────────────────────────


def test_trace_creates_langfuse_trace_with_tenant_tag():
    langfuse = MagicMock()
    obs = _observer_with(langfuse)

    with obs.trace_rag_pipeline("tenant-1", "user-1", "conv-1", "what is x?"):
        pass

    kwargs = langfuse.trace.call_args.kwargs
    assert kwargs["session_id"] == "conv-1"
    assert kwargs["user_id"] == "user-1"
    assert "tenant:tenant-1" in kwargs["tags"]


def test_trace_records_the_input_query():
    langfuse = MagicMock()
    obs = _observer_with(langfuse)
    with obs.trace_rag_pipeline("t", "u", "c", "what is x?"):
        pass
    langfuse.trace.return_value.update.assert_any_call(input="what is x?")


def test_trace_flushes_on_success():
    langfuse = MagicMock()
    obs = _observer_with(langfuse)
    with obs.trace_rag_pipeline("t", "u", "c", "q"):
        pass
    langfuse.flush.assert_called_once()


def test_trace_marks_error_and_reraises():
    langfuse = MagicMock()
    obs = _observer_with(langfuse)

    with pytest.raises(ValueError, match="pipeline blew up"):
        with obs.trace_rag_pipeline("t", "u", "c", "q"):
            raise ValueError("pipeline blew up")

    trace = langfuse.trace.return_value
    trace.update.assert_any_call(level="ERROR", status_message="pipeline blew up")
    langfuse.flush.assert_called_once()


def test_record_feedback_scores_the_trace():
    langfuse = MagicMock()
    obs = _observer_with(langfuse)
    obs.record_feedback("trace-9", 0.0, comment="unhelpful")
    langfuse.score.assert_called_once_with(
        trace_id="trace-9", name="user_feedback", value=0.0, comment="unhelpful"
    )
