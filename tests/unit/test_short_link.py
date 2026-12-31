"""Tests for the ShortLink domain entity."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from src.domain.entities.short_link import ShortLink


def _link(expires_at: datetime | None = None) -> ShortLink:
    return ShortLink(
        user_id=uuid4(),
        scode="abc123",
        original_url="https://example.com",
        click_count=0,
        created_at=None,
        expires_at=expires_at,
    )


def test_defaults() -> None:
    link = _link()
    assert link.id is None
    assert link.short_code == "abc123"
    assert link.click_count == 0
    assert link.created_at is not None
    assert link.expires_at is None


def test_is_expired_when_no_expiry_is_false() -> None:
    assert _link().is_expired() is False


def test_is_expired_with_future_expiry_is_false() -> None:
    future = datetime.now(UTC) + timedelta(hours=1)
    assert _link(expires_at=future).is_expired() is False


def test_is_expired_with_past_expiry_is_true() -> None:
    past = datetime.now(UTC) - timedelta(hours=1)
    assert _link(expires_at=past).is_expired() is True


def test_increment_clicks() -> None:
    link = _link()
    link.increment_clicks()
    assert link.click_count == 1


def test_repr_contains_code() -> None:
    assert "abc123" in repr(_link())
