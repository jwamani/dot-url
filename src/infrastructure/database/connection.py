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


def create_engine(db_url: str, metrics: Metrics, query_timeout: float) -> AsyncEngine:
    engine = create_async_engine(
        db_url,
        pool_pre_ping=True,
        pool_recycle=3600,
        pool_size=CONNECTIONS,
        # Temporary connections are closed after use, and reopening them means logging in again:
        # it used 28% of our CPU.
        max_overflow=0,
        connect_args={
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
