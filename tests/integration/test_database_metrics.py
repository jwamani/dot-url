"""The database metrics must match what a use case really does."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.infrastructure.database.connection import create_engine, create_session_factory
from src.infrastructure.database.unit_of_work import UnitOfWork
from src.infrastructure.observability.metrics import Metrics
from tests.integration.conftest import LinkFactory


@pytest.fixture
def metrics() -> Metrics:
    return Metrics()


@pytest.fixture
async def observed_engine(database_url: str, metrics: Metrics) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(database_url, metrics)
    yield engine
    await engine.dispose()


async def test_a_redirect_reports_each_operation_once(
    observed_engine: AsyncEngine, metrics: Metrics, link_factory: LinkFactory
) -> None:
    link = await link_factory()
    uow = UnitOfWork(create_session_factory(observed_engine), metrics)

    await ResolveShortLink(uow).execute(link.short_code)

    for operation in ("acquire", "select", "update", "commit"):
        labels = {"operation": operation}
        count = metrics.registry.get_sample_value("db_operation_duration_seconds_count", labels)
        assert count == 1, operation


async def test_pool_reports_connections_in_use(
    observed_engine: AsyncEngine, metrics: Metrics
) -> None:
    def connections(state: str) -> float | None:
        return metrics.registry.get_sample_value("db_pool_connections", {"state": state})

    async with observed_engine.connect():
        assert connections("in_use") == 1
    assert connections("in_use") == 0
    assert connections("idle") == 1
