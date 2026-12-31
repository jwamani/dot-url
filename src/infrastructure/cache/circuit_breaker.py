from collections.abc import Callable
from time import monotonic


class CircuitBreaker:
    """Stops calls to a service that keeps failing, and checks now and then if it is back.

    Without it, every request during an outage would wait for its own timeout.
    """

    def __init__(
        self,
        failures_to_open: int = 5,
        retry_after: float = 2.0,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._failures_to_open = failures_to_open
        self._retry_after = retry_after
        self._clock = clock
        self._failures = 0
        self._retry_at: float | None = None

    def allows_call(self) -> bool:
        if self._retry_at is None:
            return True
        now = self._clock()
        if now < self._retry_at:
            return False
        # Only this caller tests the service; the others keep skipping it meanwhile.
        self._retry_at = now + self._retry_after
        return True

    def record_success(self) -> None:
        self._failures = 0
        self._retry_at = None

    def record_failure(self) -> bool:
        """Return True if this failure is the one that stopped further calls."""
        self._failures += 1
        if self._failures < self._failures_to_open:
            return False
        was_closed = self._retry_at is None
        self._retry_at = self._clock() + self._retry_after
        return was_closed
