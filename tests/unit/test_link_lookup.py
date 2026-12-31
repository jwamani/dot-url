"""Tests for finding links through the cache."""

import asyncio
from uuid import uuid4

from src.application.link_lookup import LinkLookup
from src.domain.entities.link_target import LinkTarget
from src.domain.entities.short_link import ShortLink
from tests.unit.fakes import FakeLinkCache, FakeShortLinkRepository, FakeUnitOfWork

TARGET = LinkTarget(uuid4(), "https://example.com")


def _repository() -> FakeShortLinkRepository:
    link = ShortLink(
        user_id=None,
        scode="abc123",
        original_url=TARGET.original_url,
        click_count=0,
        created_at=None,
        id=TARGET.link_id,
    )
    return FakeShortLinkRepository([link])


async def test_second_lookup_does_not_query() -> None:
    links = _repository()
    lookup = LinkLookup(lambda: FakeUnitOfWork(links=links), FakeLinkCache())

    assert await lookup.find("abc123") == TARGET
    assert await lookup.find("abc123") == TARGET
    assert links.target_queries == 1


async def test_missing_code_is_remembered() -> None:
    links = _repository()
    lookup = LinkLookup(lambda: FakeUnitOfWork(links=links), FakeLinkCache())

    assert await lookup.find("nope") is None
    assert await lookup.find("nope") is None
    assert links.target_queries == 1


async def test_simultaneous_lookups_share_one_query() -> None:
    links = _repository()
    lookup = LinkLookup(lambda: FakeUnitOfWork(links=links), FakeLinkCache())

    found = await asyncio.gather(*(lookup.find("abc123") for _ in range(50)))

    assert found == [TARGET] * 50
    assert links.target_queries == 1


async def test_a_cancelled_request_does_not_cancel_the_others() -> None:
    links = _repository()
    lookup = LinkLookup(lambda: FakeUnitOfWork(links=links), FakeLinkCache())
    first = asyncio.create_task(lookup.find("abc123"))
    second = asyncio.create_task(lookup.find("abc123"))
    while links.target_queries == 0:  # noqa: ASYNC110  # Until the shared query has begun.
        await asyncio.sleep(0)

    first.cancel()

    assert await second == TARGET


async def test_impossible_code_reaches_neither_cache_nor_database() -> None:
    links, cache = _repository(), FakeLinkCache()

    assert await LinkLookup(lambda: FakeUnitOfWork(links=links), cache).find("a" * 11) is None
    assert links.target_queries == 0
    assert cache.entries == {}
