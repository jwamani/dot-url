import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from src.domain.exceptions.limit_exceptions import ServiceUnavailableError
from src.infrastructure.observability.metrics import Metrics


class Bulkhead:
    """Limits how many requests use one resource, and how many may wait for it.

    Named after the walls that keep one leak from sinking a whole ship: when the resource is
    slow, only the requests that need it are refused, and the others keep working.
    """

    def __init__(
        self, name: str, metrics: Metrics, running: int, waiting: int, max_wait: float
    ) -> None:
        self._name = name
        self._metrics = metrics
        self._slots = asyncio.Semaphore(running)
        self._waiting = 0
        self._max_waiting = waiting
        self._max_wait = max_wait

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        await self.acquire()
        try:
            yield
        finally:
            self.release()

    async def acquire(self) -> None:
        if not self._slots.locked():
            await self._slots.acquire()
            return
        if self._waiting >= self._max_waiting:
            raise self._refusal()
        self._waiting += 1
        try:
            async with asyncio.timeout(self._max_wait):
                await self._slots.acquire()
        except TimeoutError:
            raise self._refusal() from None
        finally:
            self._waiting -= 1

    def release(self) -> None:
        self._slots.release()

    def _refusal(self) -> ServiceUnavailableError:
        self._metrics.refused.labels(self._name).inc()
        return ServiceUnavailableError(f"Too many requests are waiting for: {self._name}")
