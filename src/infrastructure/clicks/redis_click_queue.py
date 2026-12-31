import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.application.interfaces.click_queue import IClickQueue
from src.domain.entities.click import Click
from src.infrastructure.cache.circuit_breaker import CircuitBreaker
from src.infrastructure.clicks.encoding import FIELD, STREAM, TRACE_FIELD, encode
from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.observability.tracing import current_trace

logger = logging.getLogger(__name__)

# About 30 MB. Redis could also drop the oldest entries at a limit, but that loses clicks
# silently, so a full queue refuses new ones instead.
MAX_QUEUED_CLICKS = 100_000

_ADD_UNLESS_FULL = """
if redis.call('XLEN', KEYS[1]) >= tonumber(ARGV[1]) then return 0 end
redis.call('XADD', KEYS[1], '*', unpack(ARGV, 2))
return 1
"""


class RedisClickQueue(IClickQueue):
    def __init__(
        self,
        redis: Redis,
        metrics: Metrics,
        breaker: CircuitBreaker,
        limit: int = MAX_QUEUED_CLICKS,
    ) -> None:
        self._add = redis.register_script(_ADD_UNLESS_FULL)
        self._metrics = metrics
        self._breaker = breaker
        self._limit = limit

    async def add(self, click: Click) -> bool:
        result = await self._try_add(click)
        self._metrics.clicks_queued.labels(result).inc()
        return result == "queued"

    async def _try_add(self, click: Click) -> str:
        if not self._breaker.allows_call():
            return "skipped"
        try:
            with self._metrics.time_cache("queue_click"):
                fields: list[str | bytes] = [FIELD, encode(click)]
                if (trace := current_trace()) is not None:
                    fields += [TRACE_FIELD, trace]
                added = await self._add(keys=[STREAM], args=[self._limit, *fields])
        except RedisError as error:
            if self._breaker.record_failure():
                logger.warning("Redis is unavailable, writing clicks directly: %s", error)
            return "error"
        self._breaker.record_success()
        return "queued" if added else "full"
