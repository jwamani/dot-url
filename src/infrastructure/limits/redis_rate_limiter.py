import hashlib
import hmac
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.application.interfaces.rate_limiter import IRateLimiter, RateLimit
from src.domain.exceptions.limit_exceptions import RateLimitExceededError
from src.infrastructure.cache.circuit_breaker import CircuitBreaker
from src.infrastructure.observability.metrics import Metrics

logger = logging.getLogger(__name__)

# Stores a single time per visitor: when their allowance will be full again. Each request moves
# it forward by one interval, and a request that would move it too far is refused. Redis runs a
# script without interruption, so simultaneous requests cannot both take the last place.
# The clock is Redis's own, because the clocks of our servers may differ.
_COUNT = """
local time = redis.call('TIME')
local now = time[1] + time[2] / 1e6
local interval, allowed = tonumber(ARGV[1]), tonumber(ARGV[2])
local full_at = math.max(tonumber(redis.call('GET', KEYS[1]) or 0), now)
local wait = full_at - now - (allowed - 1) * interval
if wait > 0.00001 then return tostring(wait) end
full_at = full_at + interval
redis.call('SET', KEYS[1], string.format('%.6f', full_at), 'PX', math.ceil((full_at - now) * 1000))
return '0'
"""


class RedisRateLimiter(IRateLimiter):
    """One count for all API processes. Without Redis, everyone is let through.

    Refusing everyone instead would turn a Redis outage into an outage of the service, and the
    bulkheads still protect it meanwhile.
    """

    def __init__(
        self, redis: Redis, metrics: Metrics, breaker: CircuitBreaker, secret: str | None
    ) -> None:
        self._count = redis.register_script(_COUNT)
        self._metrics = metrics
        self._breaker = breaker
        self._secret = (secret or "").encode()

    async def check(self, limit: RateLimit, who: str) -> None:
        if not self._breaker.allows_call():
            return
        # Hashed, because Redis also writes to disk and addresses do not belong there.
        visitor = hmac.new(self._secret, who.encode(), hashlib.sha256).hexdigest()[:32]
        try:
            with self._metrics.time_cache("rate_limit"):
                wait = await self._count(
                    keys=[f"limit:v1:{limit.name}:{visitor}"],
                    args=[limit.seconds / limit.allowed, limit.allowed],
                )
        except RedisError as error:
            if self._breaker.record_failure():
                logger.warning("Redis is unavailable, rate limits are off: %s", error)
            return
        self._breaker.record_success()
        if float(wait) > 0:
            self._metrics.refused.labels(f"{limit.name}_limit").inc()
            raise RateLimitExceededError(float(wait))
