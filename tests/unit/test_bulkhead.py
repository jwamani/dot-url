"""Tests for limiting how many requests use, and wait for, one resource."""

import asyncio

import pytest

from src.domain.exceptions.limit_exceptions import ServiceUnavailableError
from src.infrastructure.limits.bulkhead import Bulkhead
from src.infrastructure.observability.metrics import Metrics


def _bulkhead(metrics: Metrics, max_wait: float = 5) -> Bulkhead:
    return Bulkhead("test", metrics, running=1, waiting=1, max_wait=max_wait)


async def test_refuses_at_once_when_the_waiting_line_is_full() -> None:
    metrics = Metrics()
    bulkhead = _bulkhead(metrics)
    await bulkhead.acquire()
    waiting = asyncio.create_task(bulkhead.acquire())
    await asyncio.sleep(0)

    with pytest.raises(ServiceUnavailableError):
        await bulkhead.acquire()

    refused = metrics.registry.get_sample_value("requests_refused_total", {"reason": "test"})
    assert refused == 1
    bulkhead.release()
    async with asyncio.timeout(1):
        await waiting


async def test_refuses_after_waiting_too_long() -> None:
    bulkhead = _bulkhead(Metrics(), max_wait=0.01)
    await bulkhead.acquire()

    with pytest.raises(ServiceUnavailableError):
        await bulkhead.acquire()


async def test_place_is_free_again_after_an_error() -> None:
    bulkhead = _bulkhead(Metrics())

    async def fail() -> None:
        async with bulkhead.slot():
            raise ValueError("broken")

    with pytest.raises(ValueError, match="broken"):
        await fail()

    async with asyncio.timeout(1), bulkhead.slot():
        pass


async def test_disconnecting_while_waiting_leaves_the_line() -> None:
    bulkhead = _bulkhead(Metrics())
    await bulkhead.acquire()
    disconnected = asyncio.create_task(bulkhead.acquire())
    await asyncio.sleep(0)
    disconnected.cancel()
    await asyncio.gather(disconnected, return_exceptions=True)

    # The only place in the line is free for someone else.
    async with asyncio.timeout(1):
        waiting = asyncio.create_task(bulkhead.acquire())
        await asyncio.sleep(0)
        bulkhead.release()
        await waiting
