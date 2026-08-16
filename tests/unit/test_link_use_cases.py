"""Tests for the short-link use cases."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from src.application.dtos.link_dtos import CreateShortLinkRequest
from src.application.use_cases.create_short_link import CreateShortLink
from src.application.use_cases.get_link_stats import GetLinkStats
from src.application.use_cases.resolve_short_link import ResolveShortLink
from src.domain.entities.short_link import ShortLink
from src.domain.exceptions.link_exceptions import LinkExpiredError, LinkNotFoundError

from fakes import FakeIdGenerator, FakeShortLinkRepository, FakeUnitOfWork


def _link(code: str, **overrides) -> ShortLink:
    fields = {
        "user_id": uuid4(),
        "scode": code,
        "original_url": "https://example.com",
        "click_count": 0,
        "created_at": None,
    }
    fields.update(overrides)
    return ShortLink(**fields)


async def test_create_short_link_success():
    usecase = CreateShortLink(FakeUnitOfWork(), FakeIdGenerator())
    response = await usecase.execute(
        CreateShortLinkRequest(
            original_url="https://example.com/landing", user_id=uuid4()
        )
    )

    assert response.id
    assert response.original_url == "https://example.com/landing"
    assert response.click_count == 0


async def test_resolve_increments_clicks():
    link = _link("abc123")
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([link]))

    resolved = await ResolveShortLink(uow).execute("abc123")

    assert resolved.short_code == "abc123"
    assert resolved.click_count == 1


async def test_resolve_missing_raises_not_found():
    with pytest.raises(LinkNotFoundError):
        await ResolveShortLink(FakeUnitOfWork()).execute("nope")


async def test_resolve_expired_raises():
    expired = _link(
        "expired", expires_at=datetime.now(timezone.utc) - timedelta(hours=1)
    )
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([expired]))

    with pytest.raises(LinkExpiredError):
        await ResolveShortLink(uow).execute("expired")


async def test_stats_returns_link_details():
    link = _link("abc123")
    link.id = uuid4()
    uow = FakeUnitOfWork(links=FakeShortLinkRepository([link]))

    response = await GetLinkStats(uow).execute("abc123")

    assert response.id
    assert response.original_url == "https://example.com"
    assert response.click_count == 0


async def test_stats_missing_raises_not_found():
    with pytest.raises(LinkNotFoundError):
        await GetLinkStats(FakeUnitOfWork()).execute("nope")