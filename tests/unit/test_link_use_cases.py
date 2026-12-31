"""Tests for the short-link use cases."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import HttpUrl

from src.application.dtos.link_dtos import CreateShortLinkRequest
from src.application.use_cases.create_short_link import CreateShortLink
from src.application.use_cases.get_link_stats import GetLinkStats
from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.domain.entities.short_link import ShortLink
from src.domain.exceptions.link_exceptions import LinkExpiredError, LinkNotFoundError
from tests.unit.fakes import FakeIdGenerator, FakeShortLinkRepository, FakeUnitOfWork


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
    usecase = CreateShortLink(FakeUnitOfWork(), FakeIdGenerator())
    response = await usecase.execute(
        CreateShortLinkRequest(original_url=HttpUrl("https://example.com/landing"), user_id=uuid4())
    )

    assert response.id
    assert response.original_url == "https://example.com/landing"
    assert response.short_code == "abc123"
    assert response.click_count == 0


async def test_resolve_increments_clicks() -> None:
    link = _link("abc123")
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([link]))

    resolved = await ResolveShortLink(uow).execute("abc123")

    assert resolved.short_code == "abc123"
    assert resolved.click_count == 1


async def test_resolve_missing_raises_not_found() -> None:
    with pytest.raises(LinkNotFoundError):
        await ResolveShortLink(FakeUnitOfWork()).execute("nope")


async def test_resolve_expired_raises() -> None:
    expired = _link("expired", expires_at=datetime.now(UTC) - timedelta(hours=1))
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([expired]))

    with pytest.raises(LinkExpiredError):
        await ResolveShortLink(uow).execute("expired")


async def test_stats_returns_link_details() -> None:
    link = _link("abc123")
    link.id = uuid4()
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([link]))

    response = await GetLinkStats(uow).execute("abc123")

    assert response.id
    assert response.original_url == "https://example.com"
    assert response.click_count == 0


async def test_stats_missing_raises_not_found() -> None:
    with pytest.raises(LinkNotFoundError):
        await GetLinkStats(FakeUnitOfWork()).execute("nope")
