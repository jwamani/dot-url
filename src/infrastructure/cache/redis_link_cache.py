import json
import logging
from datetime import datetime
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.application.interfaces.link_cache import CachedLookup, ILinkCache
from src.domain.entities.link_target import LinkTarget
from src.infrastructure.cache.circuit_breaker import CircuitBreaker
from src.infrastructure.observability.metrics import Metrics

logger = logging.getLogger(__name__)

# The longest that a change made directly in the database can stay unnoticed.
FOUND_TTL_SECONDS = 300
# Shorter, because anyone can fill the cache with codes that do not exist.
MISSING_TTL_SECONDS = 30


def _key(code: str) -> str:
    # Raise the version when the stored format changes, so that old entries are ignored.
    return f"link:v2:{code}"


def _encode(target: LinkTarget | None) -> str:
    if target is None:
        return json.dumps(None)
    expires_at = target.expires_at.isoformat() if target.expires_at else None
    return json.dumps([target.link_id.hex, target.original_url, expires_at])


def _decode(payload: str | bytes) -> CachedLookup:
    value = json.loads(payload)
    if value is None:
        return CachedLookup(None)
    link_id, original_url, expires_at = value
    return CachedLookup(
        LinkTarget(
            UUID(link_id),
            original_url,
            datetime.fromisoformat(expires_at) if expires_at else None,
        )
    )


class RedisLinkCache(ILinkCache):
    def __init__(self, redis: Redis, metrics: Metrics, breaker: CircuitBreaker) -> None:
        self._redis = redis
        self._metrics = metrics
        self._breaker = breaker

    async def get(self, code: str) -> CachedLookup | None:
        if not self._breaker.allows_call():
            self._count("skipped")
            return None
        try:
            with self._metrics.time_cache("get"):
                payload = await self._redis.get(_key(code))
        except RedisError as error:
            self._count("error")
            self._record_failure(error)
            return None
        self._breaker.record_success()
        if payload is None:
            self._count("miss")
            return None
        lookup = _decode(payload)
        self._count("hit" if lookup.target else "hit_missing")
        return lookup

    async def put(self, code: str, target: LinkTarget | None) -> None:
        if not self._breaker.allows_call():
            return
        missing = target is None
        try:
            with self._metrics.time_cache("set"):
                await self._redis.set(
                    _key(code),
                    _encode(target),
                    ex=MISSING_TTL_SECONDS if missing else FOUND_TTL_SECONDS,
                    # A lookup may finish just after the link was created. Its outdated "missing"
                    # must not replace the link.
                    nx=missing,
                )
        except RedisError as error:
            self._record_failure(error)
        else:
            self._breaker.record_success()

    def _count(self, result: str) -> None:
        self._metrics.cache_lookups.labels(result).inc()

    def _record_failure(self, error: RedisError) -> None:
        # Logged once per outage. The metrics count every failure.
        if self._breaker.record_failure():
            logger.warning("Redis is unavailable, using Postgres only: %s", error)
