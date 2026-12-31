import asyncio

import asyncpg
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.infrastructure.observability.database import observe_pool, observe_queries
from src.infrastructure.observability.metrics import Metrics

CONNECTIONS = 15
CONNECT_TIMEOUT_SECONDS = 2.0
CLOSE_TIMEOUT_SECONDS = 1.0


class BoundedCloseConnection(asyncpg.Connection):
    """A connection that can be closed even if the server is frozen.

    Closing during a query first asks the server to cancel it. asyncpg waits for that without a
    limit, whatever timeout it is given, so requests hung for as long as the server did.
    """

    # The parameter belongs to asyncpg's method, which this replaces.
    async def close(self, *, timeout: float | None = None) -> None:  # noqa: ASYNC109
        limit = CLOSE_TIMEOUT_SECONDS if timeout is None else min(timeout, CLOSE_TIMEOUT_SECONDS)
        # When this runs out, asyncpg gives up on being polite and cuts the connection.
        async with asyncio.timeout(limit):
            await super().close(timeout=timeout)


def create_engine(db_url: str, metrics: Metrics, query_timeout: float) -> AsyncEngine:
    engine = create_async_engine(
        db_url,
        # Otherwise a failed query puts its values into the log, such as password hashes.
        hide_parameters=True,
        pool_pre_ping=True,
        pool_recycle=3600,
        pool_size=CONNECTIONS,
        # Temporary connections are closed after use, and reopening them means logging in again:
        # it used 28% of our CPU.
        max_overflow=0,
        connect_args={
            "connection_class": BoundedCloseConnection,
            "timeout": CONNECT_TIMEOUT_SECONDS,
            # Postgres stops a slow query itself, which also ends the work there.
            "server_settings": {"statement_timeout": str(int(query_timeout * 1000))},
            # If Postgres is too stuck even for that, we stop waiting a little later.
            "command_timeout": query_timeout + 0.5,
        },
    )
    observe_queries(engine, metrics)
    observe_pool(engine, metrics, limit=CONNECTIONS)
    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
