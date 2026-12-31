"""The clicks table is split by month. These tests use a database of their own to change it."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from alembic import command
from src.domain.entities.click import Click
from src.infrastructure.clicks.partitions import MONTHS_AHEAD, ClickPartitions, add_months
from src.infrastructure.repositories.click_repository import ClickRepository

BEFORE = "d4b8f16e2c73"
LINK = UUID("00000000-0000-0000-0000-000000000001")
ADD_LINK = text(
    "INSERT INTO short_links (id, short_code, original_url) "
    "VALUES (:id, 'abc123', 'https://example.com')"
).bindparams(id=LINK)
TOTALS = text("SELECT (SELECT click_count FROM short_links), (SELECT count(*) FROM link_clicks)")


@pytest.fixture
async def engine(empty_database_url: str) -> AsyncIterator[AsyncEngine]:
    await asyncio.to_thread(command.upgrade, Config("alembic.ini"), "head")
    engine = create_async_engine(make_url(empty_database_url).set(drivername="postgresql+asyncpg"))
    async with engine.begin() as connection:
        await connection.execute(ADD_LINK)
    yield engine
    await engine.dispose()


async def _record(engine: AsyncEngine, *clicks: Click) -> int:
    async with AsyncSession(engine) as session, session.begin():
        return await ClickRepository(session).record(clicks)


async def _partitions(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        names = await connection.scalars(
            text(
                "SELECT inhrelid::regclass::text FROM pg_inherits "
                "WHERE inhparent = 'link_clicks'::regclass"
            )
        )
        return set(names)


def _click(day: date) -> Click:
    return Click(uuid4(), LINK, datetime(day.year, day.month, day.day, 12, tzinfo=UTC))


async def test_there_is_always_room_for_the_coming_months(engine: AsyncEngine) -> None:
    today = datetime.now(UTC).date()
    partitions = ClickPartitions(engine, keep_months=12)

    # Two workers may start at the same time.
    await asyncio.gather(partitions.maintain(today), partitions.maintain(today))
    after_once = await _partitions(engine)
    await partitions.maintain(today)

    assert await _partitions(engine) == after_once
    months = [add_months(today, n) for n in range(MONTHS_AHEAD + 1)]
    assert await _record(engine, *(_click(month) for month in months)) == len(months)


async def test_old_months_are_dropped_but_totals_stay(engine: AsyncEngine) -> None:
    today = datetime.now(UTC).date()
    partitions = ClickPartitions(engine, keep_months=2)
    await partitions.maintain(today)
    old, recent = _click(today), _click(add_months(today, 3))
    await _record(engine, old, recent)

    # The first partition ends in two months, and is kept for two more after that.
    await partitions.maintain(add_months(today, 3))
    assert "link_clicks_history" in await _partitions(engine)
    await partitions.maintain(add_months(today, 4))
    assert "link_clicks_history" not in await _partitions(engine)

    async with engine.connect() as connection:
        assert tuple((await connection.execute(TOTALS)).one()) == (2, 1)


async def test_repeated_click_is_counted_once_across_partitions(engine: AsyncEngine) -> None:
    await ClickPartitions(engine, keep_months=12).maintain()
    clicks = [_click(add_months(datetime.now(UTC).date(), n)) for n in range(4)]

    assert await _record(engine, *clicks) == 4
    assert await _record(engine, *clicks) == 0


def test_existing_clicks_survive_the_migration_both_ways(empty_database_url: str) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, BEFORE)
    database = create_engine(empty_database_url)
    clicks = [
        {"id": uuid4(), "link": LINK, "at": datetime.now(UTC) - timedelta(days=30 * n)}
        for n in range(5)
    ]
    with database.begin() as connection:
        connection.execute(ADD_LINK)
        connection.execute(
            text("INSERT INTO link_clicks (id, link_id, clicked_at) VALUES (:id, :link, :at)"),
            clicks,
        )
    expected = {(click["id"], click["at"]) for click in clicks}

    for step in ("head", BEFORE, "head"):
        (command.downgrade if step == BEFORE else command.upgrade)(config, step)
        with database.connect() as connection:
            rows = connection.execute(text("SELECT id, clicked_at FROM link_clicks"))
            assert {tuple(row) for row in rows} == expected
    database.dispose()


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        (date(2027, 1, 31), 1, date(2027, 2, 1)),
        (date(2027, 1, 1), -1, date(2026, 12, 1)),
        (date(2027, 12, 15), 13, date(2029, 1, 1)),
    ],
)
def test_add_months(day: date, months: int, expected: date) -> None:
    assert add_months(day, months) == expected
