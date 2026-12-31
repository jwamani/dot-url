"""A frozen Postgres accepts connections and never answers, which is worse than one that is down."""

import asyncio
from time import perf_counter

import pytest
from sqlalchemy import text
from testcontainers.community.postgres import PostgresContainer

from src.domain.exceptions.limit_exceptions import ServiceUnavailableError
from src.infrastructure.database.connection import create_engine, create_session_factory
from src.infrastructure.observability.metrics import Metrics
from tests.integration.conftest import unit_of_work


# Which limit runs out first, the one for the query or for getting a connection, decides how
# the libraries clean up. 2 seconds is what we use.
@pytest.mark.parametrize("query_timeout", [0.5, 2.0])
async def test_every_request_gets_an_answer_within_seconds(query_timeout: float) -> None:
    # A server of its own, because the others must not freeze.
    with PostgresContainer("postgres:18-alpine", driver="asyncpg") as postgres:
        engine = create_engine(postgres.get_connection_url(), Metrics(), query_timeout)
        sessions = create_session_factory(engine)

        async def use_database() -> float:
            started = perf_counter()
            session = sessions()
            async with unit_of_work(lambda: session, Metrics()):
                await session.execute(text("SELECT 1"))
            return perf_counter() - started

        async def refused_after() -> float:
            started = perf_counter()
            with pytest.raises(ServiceUnavailableError):
                await use_database()
            return perf_counter() - started

        # Fills the pool, so that both old and new connections are tried while it is frozen.
        await asyncio.gather(*(use_database() for _ in range(5)))
        container = postgres.get_wrapped_container()
        container.pause()
        try:
            waits = await asyncio.gather(*(refused_after() for _ in range(8)))
            waits += [await refused_after()]
        finally:
            container.unpause()

        assert max(waits) < 4
        async with asyncio.timeout(3):
            await use_database()
        await engine.dispose()
