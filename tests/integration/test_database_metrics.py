"""The database metrics must match what a use case really does."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from src.application.link_lookup import LinkLookup
from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.infrastructure.database.connection import create_engine, create_session_factory
from src.infrastructure.database.unit_of_work import UnitOfWork
from src.infrastructure.observability.metrics import Metrics
from tests.integration.conftest import LinkFactory
from tests.unit.fakes import FakeLinkCache


@pytest.fixture
def metrics() -> Metrics:
    return Metrics()


@pytest.fixture
async def observed_engine(database_url: str, metrics: Metrics) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(database_url, metrics)
    yield engine
    await engine.dispose()


async def test_a_cached_redirect_skips_the_read(
    observed_engine: AsyncEngine, metrics: Metrics, link_factory: LinkFactory
) -> None:
    sessions = create_session_factory(observed_engine)
    lookup = LinkLookup(lambda: UnitOfWork(sessions, metrics), FakeLinkCache())
    code = (await link_factory()).short_code

    async def operations_of_one_redirect() -> dict[str, float]:
        def count(operation: str) -> float:
            name, labels = "db_operation_duration_seconds_count", {"operation": operation}
            return metrics.registry.get_sample_value(name, labels) or 0

        names = ("acquire", "select", "update", "commit")
        before = {name: count(name) for name in names}
        await ResolveShortLink(UnitOfWork(sessions, metrics), lookup).execute(code)
        return {name: count(name) - before[name] for name in names}

    # Not cached yet: one transaction to read the link and one to count the click.
    assert await operations_of_one_redirect() == {
        "acquire": 2, "select": 1, "update": 1, "commit": 2,
    }  # fmt: skip
    assert await operations_of_one_redirect() == {
        "acquire": 1, "select": 0, "update": 1, "commit": 1,
    }  # fmt: skip


async def test_pool_reports_connections_in_use(
    observed_engine: AsyncEngine, metrics: Metrics
) -> None:
    def connections(state: str) -> float | None:
        return metrics.registry.get_sample_value("db_pool_connections", {"state": state})

    async with observed_engine.connect():
        assert connections("in_use") == 1
    assert connections("in_use") == 0
    assert connections("idle") == 1
