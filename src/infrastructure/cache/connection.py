from redis.asyncio import BlockingConnectionPool, Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

MAX_CONNECTIONS = 50
# Far above a normal reply, which takes under 1 ms, but short enough to give up and use Postgres.
TIMEOUT_SECONDS = 0.25


def create_redis(url: str) -> Redis:
    pool = BlockingConnectionPool.from_url(
        url,
        max_connections=MAX_CONNECTIONS,
        timeout=TIMEOUT_SECONDS,
        socket_timeout=TIMEOUT_SECONDS,
        socket_connect_timeout=TIMEOUT_SECONDS,
        # Retrying here would multiply the timeout. Postgres is the retry.
        retry=Retry(NoBackoff(), 0),
    )
    return Redis.from_pool(pool)
