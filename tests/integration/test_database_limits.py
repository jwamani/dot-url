"""A slow or missing database must cost a request a short wait, not an endless one."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.domain.entities.click import Click
from src.domain.exceptions.limit_exceptions import ServiceUnavailableError
from src.infrastructure.database.connection import create_engine, create_session_factory
from src.infrastructure.observability.metrics import Metrics
from tests.integration.conftest import LinkFactory, unit_of_work


@pytest.fixture
async def impatient_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(database_url, Metrics(), query_timeout=0.2)
    yield engine
    await engine.dispose()


async def test_waiting_for_a_lock_ends_at_the_time_limit(
    impatient_engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    link_factory: LinkFactory,
) -> None:
    sessions, metrics = create_session_factory(impatient_engine), Metrics()
    link = await link_factory()
    assert link.id is not None
    click = Click(uuid4(), link.id, datetime.now(UTC))

    async with session_factory.begin() as holder:
        await holder.execute(text("SELECT 1 FROM short_links FOR UPDATE"))
        started = perf_counter()
        with pytest.raises(ServiceUnavailableError):
            async with unit_of_work(sessions, metrics) as uow:
                await uow.clicks.record([click])
        assert perf_counter() - started < 1

    # The connection is still usable, and nothing was half done.
    async with unit_of_work(sessions, metrics) as uow:
        assert await uow.clicks.record([click]) == 1


async def test_unreachable_database_is_reported_as_unavailable() -> None:
    engine = create_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none", Metrics(), 1)

    with pytest.raises(ServiceUnavailableError):
        async with unit_of_work(create_session_factory(engine), Metrics()):
            pass


async def test_mistakes_in_queries_are_not_disguised(impatient_engine: AsyncEngine) -> None:
    sessions = create_session_factory(impatient_engine)
    session = sessions()
    uow = unit_of_work(lambda: session, Metrics())

    with pytest.raises(ProgrammingError):
        async with uow:
            await session.execute(text("SELECT * FROM no_such_table"))


async def test_failures_return_every_connection(impatient_engine: AsyncEngine) -> None:
    sessions, metrics = create_session_factory(impatient_engine), Metrics()

    async def slow_query() -> None:
        session = sessions()
        async with unit_of_work(lambda: session, metrics):
            await session.execute(text("SELECT pg_sleep(5)"))

    results = await asyncio.gather(*(slow_query() for _ in range(80)), return_exceptions=True)

    assert {type(result) for result in results} == {ServiceUnavailableError}
    async with asyncio.timeout(2), unit_of_work(sessions, metrics):
        pass


async def test_errors_never_contain_the_values_of_a_query(impatient_engine: AsyncEngine) -> None:
    """Errors end up in the log, and values can be email addresses and password hashes."""
    async with impatient_engine.connect() as connection:
        with pytest.raises(ProgrammingError) as error:
            await connection.execute(
                text("INSERT INTO nowhere (email) VALUES (:email)"),
                {"email": "someone@example.com"},
            )

    assert "nowhere" in str(error.value)
    assert "someone@example.com" not in str(error.value)
