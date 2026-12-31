"""Tests for the circuit breaker."""

from src.infrastructure.cache.circuit_breaker import CircuitBreaker


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def test_opens_after_repeated_failures_only() -> None:
    breaker = CircuitBreaker(failures_to_open=2, clock=Clock())

    assert breaker.record_failure() is False
    assert breaker.allows_call()
    assert breaker.record_failure() is True
    assert not breaker.allows_call()


def test_a_success_resets_the_count() -> None:
    breaker = CircuitBreaker(failures_to_open=2, clock=Clock())

    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()

    assert breaker.allows_call()


def test_lets_one_caller_test_the_service_then_recovers() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failures_to_open=1, retry_after=2, clock=clock)
    breaker.record_failure()

    clock.now = 2.5
    assert breaker.allows_call()
    assert not breaker.allows_call()

    breaker.record_success()
    assert breaker.allows_call()
