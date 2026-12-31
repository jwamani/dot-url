"""Clicks that arrive at the same time must all be counted, and each only once.

See docs/learning/01-lost-updates.md for the full explanation.
"""

import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.domain.entities.click import Click
from src.infrastructure.repositories.click_repository import ClickRepository
from tests.integration.conftest import LinkFactory

SessionFactory = async_sessionmaker[AsyncSession]


def _click(link_id: UUID | None) -> Click:
    assert link_id is not None
    return Click(id=uuid4(), link_id=link_id, clicked_at=datetime.now(UTC))


async def _record(session_factory: SessionFactory, *clicks: Click) -> int:
    async with session_factory.begin() as session:
        return await ClickRepository(session).record(clicks)


async def _wait_for_blocked_query(session_factory: SessionFactory) -> None:
    """Return once some query is waiting for a lock that another transaction holds."""
    async with asyncio.timeout(5), session_factory() as session:
        # Postgres cannot signal that a query is blocked, so polling is the only way.
        while not await session.scalar(  # noqa: ASYNC110
            text("SELECT count(*) FROM pg_locks WHERE NOT granted")
        ):
            await asyncio.sleep(0.01)


async def _totals(session_factory: SessionFactory) -> tuple[int, int]:
    """Return the sum of the links' totals and the number of stored clicks."""
    async with session_factory() as session:
        total = await session.scalar(text("SELECT sum(click_count) FROM short_links"))
        stored = await session.scalar(text("SELECT count(*) FROM link_clicks"))
    return total or 0, stored or 0


async def test_overlapping_clicks_are_both_counted(
    session_factory: SessionFactory, link_factory: LinkFactory
) -> None:
    """Force the one interleaving that loses an update, instead of hoping for it."""
    link = await link_factory()

    async with session_factory.begin() as first:
        await ClickRepository(first).record([_click(link.id)])
        # The first click is written but not committed, so the second cannot see it
        # and has to wait for its row lock.
        second = asyncio.create_task(_record(session_factory, _click(link.id)))
        await _wait_for_blocked_query(session_factory)
    await second

    assert await _totals(session_factory) == (2, 2)


async def test_batches_with_the_same_links_do_not_deadlock(
    session_factory: SessionFactory, link_factory: LinkFactory
) -> None:
    links = [await link_factory() for _ in range(20)]
    clicks = [_click(link.id) for link in links]
    again = [_click(link.id) for link in reversed(links)]

    async with asyncio.timeout(10):
        await asyncio.gather(
            *(_record(session_factory, *batch) for batch in (clicks, again) for _ in range(5))
        )

    # Every batch was sent five times, but each click counts once.
    assert await _totals(session_factory) == (40, 40)


async def test_repeated_click_is_counted_once(
    session_factory: SessionFactory, link_factory: LinkFactory
) -> None:
    click = _click((await link_factory()).id)

    assert await _record(session_factory, click) == 1
    assert await _record(session_factory, click) == 0
    assert await _totals(session_factory) == (1, 1)


async def test_click_on_a_deleted_link_does_not_block_the_batch(
    session_factory: SessionFactory, link_factory: LinkFactory
) -> None:
    link = await link_factory()

    assert await _record(session_factory, _click(uuid4()), _click(link.id)) == 1
    assert await _totals(session_factory) == (1, 1)
