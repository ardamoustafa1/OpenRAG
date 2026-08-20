"""Tests for the global circuit breakers protecting external services."""

from unittest.mock import MagicMock

import pybreaker
import pytest

from app.core.circuit_breaker import (
    CircuitBreakerListener,
    llm_breaker,
    stripe_breaker,
)


def test_llm_breaker_configuration():
    assert llm_breaker.fail_max == 5
    assert llm_breaker.reset_timeout == 60


def test_stripe_breaker_configuration():
    assert stripe_breaker.fail_max == 3
    assert stripe_breaker.reset_timeout == 30


def test_breakers_have_listeners_attached():
    assert any(
        isinstance(listener, CircuitBreakerListener)
        for listener in llm_breaker.listeners
    )
    assert any(
        isinstance(listener, CircuitBreakerListener)
        for listener in stripe_breaker.listeners
    )


def test_listener_logs_state_change_without_raising():
    listener = CircuitBreakerListener()
    breaker = MagicMock()
    breaker.name = "llm"
    old, new = MagicMock(), MagicMock()
    old.name, new.name = "closed", "open"
    listener.state_change(breaker, old, new)  # must not raise


def test_breaker_opens_after_fail_max_and_short_circuits():
    """A fresh breaker must trip once fail_max consecutive failures occur."""
    breaker = pybreaker.CircuitBreaker(
        fail_max=2, reset_timeout=60, listeners=[CircuitBreakerListener()]
    )

    def boom():
        raise RuntimeError("service down")

    # The failure that trips the breaker surfaces as CircuitBreakerError, so
    # accept either the original error or the trip.
    for _ in range(2):
        with pytest.raises((RuntimeError, pybreaker.CircuitBreakerError)):
            breaker.call(boom)

    assert breaker.current_state == "open"

    # Further calls are rejected without invoking the wrapped function.
    calls = []

    def tracked():
        calls.append(1)

    with pytest.raises(pybreaker.CircuitBreakerError):
        breaker.call(tracked)
    assert calls == []


def test_breaker_passes_through_successful_calls():
    breaker = pybreaker.CircuitBreaker(fail_max=2, reset_timeout=60)
    assert breaker.call(lambda: "ok") == "ok"
    assert breaker.current_state == "closed"


def test_breaker_failure_count_resets_on_success():
    breaker = pybreaker.CircuitBreaker(fail_max=3, reset_timeout=60)

    def boom():
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        breaker.call(boom)
    assert breaker.fail_counter == 1

    breaker.call(lambda: "ok")
    assert breaker.fail_counter == 0
