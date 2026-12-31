"""Clicks on their way from the queue to the database, including when things go wrong."""

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.application.click_writer import ClickWriter
from src.domain.entities.click import Click
from src.infrastructure.cache.circuit_breaker import CircuitBreaker
from src.infrastructure.cache.connection import create_redis
from src.infrastructure.clicks.encoding import STREAM
from src.infrastructure.clicks.partitions import ClickPartitions
from src.infrastructure.clicks.redis_click_consumer import RedisClickConsumer
from src.infrastructure.clicks.redis_click_queue import RedisClickQueue
from src.infrastructure.database.unit_of_work import UnitOfWork
from src.infrastructure.observability.metrics import Metrics
from src.worker import write_until_stopped
from tests.integration.conftest import LinkFactory, unit_of_work

UowFactory = Callable[[], UnitOfWork]


@pytest.fixture
async def redis(redis_url: str) -> AsyncIterator[Redis]:
    client = create_redis(redis_url, timeout=5)
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


@pytest.fixture
def new_uow(session_factory: async_sessionmaker[AsyncSession]) -> UowFactory:
    return lambda: unit_of_work(session_factory, Metrics())


@pytest.fixture
async def link_id(link_factory: LinkFactory) -> UUID:
    link = await link_factory()
    assert link.id is not None
    return link.id


def _queue(redis: Redis, limit: int = 1000) -> RedisClickQueue:
    return RedisClickQueue(redis, Metrics(), CircuitBreaker(), limit)


async def _consumer(redis: Redis, name: str = "worker") -> RedisClickConsumer:
    # Takes over the clicks of other workers at once, instead of after 30 seconds.
    consumer = RedisClickConsumer(redis, name, abandoned_after=0)
    await consumer.prepare()
    return consumer


def _click(link_id: UUID) -> Click:
    return Click(uuid4(), link_id, datetime.now(UTC), ip_hash="ab" * 32, user_agent="Mozilla/5.0")


async def _count(session: AsyncSession) -> int:
    # A new transaction each time, to see what others have committed since.
    await session.rollback()
    return await session.scalar(text("SELECT sum(click_count) FROM short_links")) or 0


async def test_queued_clicks_reach_the_database_unchanged(
    redis: Redis, new_uow: UowFactory, link_id: UUID, db_session: AsyncSession
) -> None:
    click = _click(link_id)
    assert await _queue(redis).add(click)
    consumer = await _consumer(redis)

    assert await ClickWriter(consumer, new_uow).write_batch() == 1

    row = (
        await db_session.execute(
            text("SELECT id, link_id, clicked_at, ip_hash, user_agent FROM link_clicks")
        )
    ).one()
    assert Click(*row) == click
    assert await _count(db_session) == 1
    assert await consumer.queue_length() == 0


async def test_crash_after_the_commit_does_not_count_twice(
    redis: Redis, new_uow: UowFactory, link_id: UUID, db_session: AsyncSession
) -> None:
    for _ in range(3):
        await _queue(redis).add(_click(link_id))
    # This worker commits, then dies before it can acknowledge.
    crashed = await _consumer(redis, "crashed")
    async with new_uow() as uow:
        await uow.clicks.record(await crashed.read())
        await uow.commit()

    survivor = await _consumer(redis, "survivor")
    assert await ClickWriter(survivor, new_uow).write_batch() == 3

    assert await _count(db_session) == 3
    assert await survivor.queue_length() == 0


async def test_crash_before_the_commit_loses_nothing(
    redis: Redis, new_uow: UowFactory, link_id: UUID, db_session: AsyncSession
) -> None:
    await _queue(redis).add(_click(link_id))
    assert len(await (await _consumer(redis, "crashed")).read()) == 1

    assert await ClickWriter(await _consumer(redis, "survivor"), new_uow).write_batch() == 1

    assert await _count(db_session) == 1


async def test_full_queue_refuses_clicks(redis: Redis, link_id: UUID) -> None:
    queue = _queue(redis, limit=2)

    assert [await queue.add(_click(link_id)) for _ in range(3)] == [True, True, False]


async def test_unreadable_click_does_not_block_the_others(
    redis: Redis, new_uow: UowFactory, link_id: UUID, db_session: AsyncSession
) -> None:
    await redis.xadd(STREAM, {"click": "not json"})
    await redis.xadd(STREAM, {"something": "else"})
    await _queue(redis).add(_click(link_id))
    consumer = await _consumer(redis)

    await ClickWriter(consumer, new_uow).write_batch()

    assert await _count(db_session) == 1
    assert await consumer.queue_length() == 0


async def test_worker_recovers_when_redis_loses_everything(
    db_engine: AsyncEngine,
    redis: Redis,
    new_uow: UowFactory,
    link_id: UUID,
    db_session: AsyncSession,
) -> None:
    consumer, stop = RedisClickConsumer(redis, "worker"), asyncio.Event()
    partitions = ClickPartitions(db_engine, keep_months=12)
    worker = asyncio.create_task(
        write_until_stopped(ClickWriter(consumer, new_uow), consumer, partitions, Metrics(), stop)
    )
    queue = _queue(redis)
    await queue.add(_click(link_id))
    async with asyncio.timeout(10):
        while await _count(db_session) < 1:  # noqa: ASYNC110  # Another connection commits it.
            await asyncio.sleep(0.02)

        await redis.flushdb()  # The queue and its consumer group are gone.
        await queue.add(_click(link_id))
        while await _count(db_session) < 2:  # noqa: ASYNC110  # As above.
            await asyncio.sleep(0.02)

        stop.set()
        await worker
