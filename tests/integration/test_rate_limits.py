"""Rate limits, on a real Redis because they depend on it running scripts one at a time."""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
from redis.asyncio import Redis

from src.application.interfaces.rate_limiter import RateLimit
from src.domain.exceptions.limit_exceptions import RateLimitExceededError
from src.infrastructure.cache.circuit_breaker import CircuitBreaker
from src.infrastructure.cache.connection import create_redis
from src.infrastructure.limits.redis_rate_limiter import RedisRateLimiter
from src.infrastructure.observability.metrics import Metrics


@pytest.fixture
async def redis(redis_url: str, empty_redis: None) -> AsyncIterator[Redis]:
    client = create_redis(redis_url, timeout=5)
    yield client
    await client.aclose()


def _limiter(redis: Redis) -> RedisRateLimiter:
    return RedisRateLimiter(redis, Metrics(), CircuitBreaker(), secret="secret")


async def _allowed(limiter: RedisRateLimiter, limit: RateLimit, who: str, times: int) -> int:
    results = await asyncio.gather(
        *(limiter.check(limit, who) for _ in range(times)), return_exceptions=True
    )
    unexpected = [r for r in results if r is not None and not isinstance(r, RateLimitExceededError)]
    assert unexpected == []
    return results.count(None)


async def test_simultaneous_requests_cannot_exceed_the_limit(redis: Redis) -> None:
    limit = RateLimit("test", allowed=5, seconds=60)
    # Two limiters, like two API processes.
    counts = await asyncio.gather(
        *(_allowed(_limiter(redis), limit, "alice", times=25) for _ in range(2))
    )

    assert sum(counts) == 5
    assert await _allowed(_limiter(redis), limit, "bob", times=1) == 1


async def test_waiting_as_long_as_told_is_enough(redis: Redis) -> None:
    limiter, limit = _limiter(redis), RateLimit("test", allowed=2, seconds=1)
    assert await _allowed(limiter, limit, "alice", times=2) == 2

    with pytest.raises(RateLimitExceededError) as refusal:
        await limiter.check(limit, "alice")
    assert 0 < refusal.value.retry_after <= 0.5
    await asyncio.sleep(refusal.value.retry_after + 0.01)

    # One place came back, not the whole allowance.
    assert await _allowed(limiter, limit, "alice", times=2) == 1


async def test_counts_disappear_and_hold_no_address(redis: Redis) -> None:
    await _limiter(redis).check(RateLimit("test", allowed=2, seconds=60), "192.0.2.1")

    [key] = await redis.keys("*")
    assert b"192.0.2.1" not in key
    assert 0 < await redis.pttl(key) <= 30_000


async def test_everyone_is_let_through_without_redis() -> None:
    unreachable = create_redis("redis://127.0.0.1:1/0")

    limit = RateLimit("test", allowed=1, seconds=60)
    assert await _allowed(_limiter(unreachable), limit, "alice", times=10) == 10


async def test_too_many_signups_get_429(api_client: httpx.AsyncClient) -> None:
    responses = [
        await api_client.post(
            "/api/users", json={"email": f"u{n}@example.com", "password": "password123"}
        )
        for n in range(11)
    ]

    assert [response.status_code for response in responses] == [200] * 10 + [429]
    assert responses[-1].json()["error"]["code"] == "rate_limit_exceeded"
    assert 0 < int(responses[-1].headers["retry-after"]) <= 360


async def test_api_calls_are_limited_per_user(api_client: httpx.AsyncClient) -> None:
    async def sign_up(email: str) -> dict[str, str]:
        user = {"email": email, "password": "password123"}
        response = await api_client.post("/api/users", json=user)
        return {"Authorization": f"Bearer {response.json()['api_key']}"}

    busy, other = await sign_up("busy@example.com"), await sign_up("other@example.com")
    allowed = 0
    # A little more than the limit gets through, because it refills while we ask.
    while (await api_client.get("/api/nothing/stats", headers=busy)).status_code == 404:
        allowed += 1
        assert allowed < 500

    assert allowed >= 120
    assert (await api_client.get("/api/nothing/stats", headers=busy)).status_code == 429
    assert (await api_client.get("/api/nothing/stats", headers=other)).status_code == 404
