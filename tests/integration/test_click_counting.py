"""Clicks that arrive at the same time must all be counted.

See docs/learning/01-lost-updates.md for the full explanation.
"""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.application.link_lookup import LinkLookup
from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.infrastructure.database.unit_of_work import UnitOfWork
from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.repositories.link_repository import ShortLinkRepository
from tests.integration.conftest import LinkFactory
from tests.unit.fakes import FakeLinkCache

SessionFactory = async_sessionmaker[AsyncSession]


async def _click(session_factory: SessionFactory, code: str) -> None:
    async with session_factory.begin() as session:
        await ShortLinkRepository(session).increment_clicks(code)


async def _wait_for_blocked_query(session_factory: SessionFactory) -> None:
    """Return once some query is waiting for a lock that another transaction holds."""
    async with asyncio.timeout(5), session_factory() as session:
        # Postgres cannot signal that a query is blocked, so polling is the only way.
        while not await session.scalar(text("SELECT count(*) FROM pg_locks WHERE NOT granted")):  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def _click_count(session_factory: SessionFactory, code: str) -> int:
    async with session_factory() as session:
        link = await ShortLinkRepository(session).get_by_code(code)
    assert link is not None
    return link.click_count


async def test_overlapping_clicks_are_both_counted(
    session_factory: SessionFactory, link_factory: LinkFactory
) -> None:
    """Force the one interleaving that loses an update, instead of hoping for it."""
    code = (await link_factory()).short_code

    async with session_factory.begin() as first:
        await ShortLinkRepository(first).increment_clicks(code)
        # The first click is written but not committed, so the second cannot see it
        # and has to wait for its row lock.
        second = asyncio.create_task(_click(session_factory, code))
        await _wait_for_blocked_query(session_factory)
    await second

    assert await _click_count(session_factory, code) == 2


async def test_concurrent_redirects_are_all_counted(
    session_factory: SessionFactory, link_factory: LinkFactory
) -> None:
    code = (await link_factory()).short_code

    metrics = Metrics()

    def new_uow() -> UnitOfWork:
        return UnitOfWork(session_factory, metrics)

    lookup = LinkLookup(new_uow, FakeLinkCache())

    await asyncio.gather(*(ResolveShortLink(new_uow(), lookup).execute(code) for _ in range(50)))

    assert await _click_count(session_factory, code) == 50
