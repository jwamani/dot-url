"""Tests for the short-link use cases."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import HttpUrl

from src.application.click_recorder import ClickRecorder, Visitor
from src.application.dtos.link_dtos import CreateShortLinkRequest
from src.application.link_lookup import LinkLookup
from src.application.use_cases.create_short_link import MAX_CODE_ATTEMPTS, CreateShortLink
from src.application.use_cases.get_link_stats import GetLinkStats
from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.domain.entities.short_link import ShortLink
from src.domain.exceptions.link_exceptions import (
    LinkAlreadyExistsError,
    LinkExpiredError,
    LinkNotFoundError,
)
from tests.unit.fakes import (
    FakeClickQueue,
    FakeIdGenerator,
    FakeLinkCache,
    FakeShortLinkRepository,
    FakeUnitOfWork,
)

REQUEST = CreateShortLinkRequest(original_url=HttpUrl("https://example.com/landing"))


def _resolver(uow: FakeUnitOfWork, queue: FakeClickQueue | None = None) -> ResolveShortLink:
    recorder = ClickRecorder(queue or FakeClickQueue(), lambda: uow, ip_hash_key=None)
    return ResolveShortLink(LinkLookup(lambda: uow, FakeLinkCache()), recorder)


def _link(code: str, expires_at: datetime | None = None) -> ShortLink:
    return ShortLink(
        user_id=uuid4(),
        scode=code,
        original_url="https://example.com",
        click_count=0,
        created_at=None,
        expires_at=expires_at,
    )


async def test_create_short_link_success() -> None:
    usecase = CreateShortLink(FakeUnitOfWork(), FakeIdGenerator(), FakeLinkCache())
    response = await usecase.execute(
        CreateShortLinkRequest(original_url=HttpUrl("https://example.com/landing")), uuid4()
    )

    assert response.id
    assert response.original_url == "https://example.com/landing"
    assert response.short_code == "abc123"
    assert response.click_count == 0


async def test_resolve_records_one_click() -> None:
    link = _link("abc123")
    uow, queue = FakeUnitOfWork(links=FakeShortLinkRepository([link])), FakeClickQueue()

    resolved = await _resolver(uow, queue).execute("abc123", Visitor())

    assert resolved.original_url == "https://example.com"
    assert [click.link_id for click in queue.queued] == [link.id]


async def test_resolve_missing_raises_not_found() -> None:
    with pytest.raises(LinkNotFoundError):
        await _resolver(FakeUnitOfWork()).execute("nope", Visitor())


async def test_resolve_expired_raises() -> None:
    expired = _link("expired", expires_at=datetime.now(UTC) - timedelta(hours=1))
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([expired]))

    with pytest.raises(LinkExpiredError):
        await _resolver(uow).execute("expired", Visitor())


async def test_stats_returns_link_details() -> None:
    link = _link("abc123")
    link.id = uuid4()
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([link]))

    assert link.user_id is not None
    response = await GetLinkStats(uow).execute("abc123", link.user_id)

    assert response.id
    assert response.original_url == "https://example.com"
    assert response.click_count == 0


async def test_stats_missing_raises_not_found() -> None:
    with pytest.raises(LinkNotFoundError):
        await GetLinkStats(FakeUnitOfWork()).execute("nope", uuid4())


async def test_stats_of_another_users_link_raises_not_found() -> None:
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([_link("abc123")]))

    with pytest.raises(LinkNotFoundError):
        await GetLinkStats(uow).execute("abc123", uuid4())


async def test_resolve_inactive_raises_not_found() -> None:
    link = _link("abc123")
    link.is_active = False
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([link]))

    with pytest.raises(LinkNotFoundError):
        await _resolver(uow).execute("abc123", Visitor())


async def test_create_retries_when_the_code_is_taken() -> None:
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([_link("taken")]))
    usecase = CreateShortLink(uow, FakeIdGenerator("taken", "free"), FakeLinkCache())

    response = await usecase.execute(REQUEST, uuid4())

    assert response.short_code == "free"


async def test_create_gives_up_after_repeated_collisions() -> None:
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([_link("taken")]))
    usecase = CreateShortLink(uow, FakeIdGenerator(*["taken"] * MAX_CODE_ATTEMPTS), FakeLinkCache())

    with pytest.raises(LinkAlreadyExistsError):
        await usecase.execute(REQUEST, uuid4())


async def test_created_link_replaces_a_cached_missing_entry() -> None:
    cache = FakeLinkCache()
    await cache.put("abc123", None)

    await CreateShortLink(FakeUnitOfWork(), FakeIdGenerator("abc123"), cache).execute(
        REQUEST, uuid4()
    )

    target = cache.entries["abc123"].target
    assert target is not None
    assert target.original_url == "https://example.com/landing"
