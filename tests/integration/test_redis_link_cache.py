"""The link cache against real Redis, and against Redis servers that misbehave."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from src.application.interfaces.link_cache import CachedLookup
from src.domain.entities.link_target import LinkTarget
from src.infrastructure.cache.circuit_breaker import CircuitBreaker
from src.infrastructure.cache.connection import create_redis
from src.infrastructure.cache.redis_link_cache import RedisLinkCache
from src.infrastructure.observability.metrics import Metrics

TARGET = LinkTarget(uuid4(), "https://example.com", datetime(2030, 1, 2, 3, 4, 5, 678, tzinfo=UTC))


def _cache(redis: Redis, metrics: Metrics | None = None) -> RedisLinkCache:
    return RedisLinkCache(redis, metrics or Metrics(), CircuitBreaker())


@pytest.fixture
async def redis(redis_url: str) -> AsyncIterator[Redis]:
    client = create_redis(redis_url)
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
async def silent_redis() -> AsyncIterator[Redis]:
    """A server that accepts connections and never answers."""

    async def ignore(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while await reader.read(1024):
            pass
        writer.close()

    server = await asyncio.start_server(ignore, "127.0.0.1", 0)
    client = create_redis(f"redis://127.0.0.1:{server.sockets[0].getsockname()[1]}/0")
    yield client
    await client.aclose()
    server.close()


async def test_remembers_a_link_exactly(redis: Redis) -> None:
    cache = _cache(redis)
    assert await cache.get("abc123") is None

    await cache.put("abc123", TARGET)

    assert await cache.get("abc123") == CachedLookup(TARGET)
    assert 0 < await redis.ttl("link:v2:abc123") <= 300


async def test_remembers_a_missing_link_briefly(redis: Redis) -> None:
    cache = _cache(redis)

    await cache.put("abc123", None)

    assert await cache.get("abc123") == CachedLookup(None)
    assert 0 < await redis.ttl("link:v2:abc123") <= 30


async def test_late_missing_answer_does_not_hide_a_new_link(redis: Redis) -> None:
    cache = _cache(redis)
    await cache.put("abc123", TARGET)

    await cache.put("abc123", None)

    assert await cache.get("abc123") == CachedLookup(TARGET)


async def test_unreachable_redis_looks_like_an_empty_cache() -> None:
    client = create_redis("redis://127.0.0.1:1/0")
    cache = _cache(client)

    await cache.put("abc123", TARGET)

    assert await cache.get("abc123") is None
    await client.aclose()


async def test_silent_redis_is_given_up_on(silent_redis: Redis) -> None:
    metrics = Metrics()
    cache = _cache(silent_redis, metrics)

    def lookups(result: str) -> float | None:
        return metrics.registry.get_sample_value("cache_lookups_total", {"result": result})

    # Five timeouts at the same time cost one timeout, and open the breaker.
    assert await asyncio.gather(*(cache.get("abc123") for _ in range(5))) == [None] * 5
    started = perf_counter()
    assert await cache.get("abc123") is None

    assert perf_counter() - started < 0.05
    assert lookups("error") == 5
    assert lookups("skipped") == 1
