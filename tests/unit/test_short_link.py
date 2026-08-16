"""Tests for the ShortLink domain entity."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from src.domain.entities.short_link import ShortLink


def _link(**overrides) -> ShortLink:
    fields = {
        "user_id": uuid4(),
        "scode": "abc123",
        "original_url": "https://example.com",
        "click_count": 0,
        "created_at": None,
        "expires_at": None,
    }
    fields.update(overrides)
    return ShortLink(**fields)


def test_defaults():
    link = _link()
    assert link.id is None
    assert link.short_code == "abc123"
    assert link.click_count == 0
    assert link.created_at is not None
    assert link.expires_at is None


def test_is_expired_when_no_expiry_is_false():
    assert _link().is_expired() is False


def test_is_expired_with_future_expiry_is_false():
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    assert _link(expires_at=future).is_expired() is False


def test_is_expired_with_past_expiry_is_true():
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    assert _link(expires_at=past).is_expired() is True


def test_increment_clicks():
    link = _link()
    link.increment_clicks()
    assert link.click_count == 1


def test_repr_contains_code():
    assert "abc123" in repr(_link())