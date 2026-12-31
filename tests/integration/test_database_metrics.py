"""The database metrics must match what a use case really does."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.application.click_recorder import ClickRecorder, Visitor
from src.application.link_lookup import LinkLookup
from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.infrastructure.database.connection import (
    CONNECTIONS,
    create_engine,
    create_session_factory,
)
from src.infrastructure.database.unit_of_work import UnitOfWork
from src.infrastructure.observability.metrics import Metrics
from tests.integration.conftest import LinkFactory, unit_of_work
from tests.unit.fakes import FakeClickQueue, FakeLinkCache


@pytest.fixture
def metrics() -> Metrics:
    return Metrics()


@pytest.fixture
async def observed_engine(database_url: str, metrics: Metrics) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(database_url, metrics, query_timeout=5)
    yield engine
    await engine.dispose()


async def test_a_cached_redirect_does_not_use_the_database(
    observed_engine: AsyncEngine, metrics: Metrics, link_factory: LinkFactory
) -> None:
    sessions = create_session_factory(observed_engine)

    def new_uow() -> UnitOfWork:
        return unit_of_work(sessions, metrics)

    recorder = ClickRecorder(FakeClickQueue(), new_uow, ip_hash_key=None)
    resolve = ResolveShortLink(LinkLookup(new_uow, FakeLinkCache()), recorder)
    code = (await link_factory()).short_code

    async def operations_of_one_redirect() -> dict[str, float]:
        def count(operation: str) -> float:
            name, labels = "db_operation_duration_seconds_count", {"operation": operation}
            return metrics.registry.get_sample_value(name, labels) or 0

        names = ("acquire", "select", "insert", "update", "commit")
        before = {name: count(name) for name in names}
        await resolve.execute(code, Visitor())
        used = {name: count(name) - before[name] for name in names}
        return {name: times for name, times in used.items() if times}

    assert await operations_of_one_redirect() == {"acquire": 1, "select": 1, "commit": 1}
    assert await operations_of_one_redirect() == {}


async def test_pool_reports_connections_in_use(
    observed_engine: AsyncEngine, metrics: Metrics
) -> None:
    def connections(state: str) -> float | None:
        return metrics.registry.get_sample_value("db_pool_connections", {"state": state})

    async with observed_engine.connect():
        assert connections("in_use") == 1
    assert connections("in_use") == 0
    assert connections("idle") == 1


async def test_connections_are_reused_when_load_varies(
    observed_engine: AsyncEngine, metrics: Metrics
) -> None:
    """Opening a connection is expensive, so a burst must not close and reopen them."""

    async def query() -> None:
        async with observed_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    for _ in range(5):
        await asyncio.gather(*(query() for _ in range(CONNECTIONS)))

    assert metrics.registry.get_sample_value("db_connections_opened_total") == CONNECTIONS
