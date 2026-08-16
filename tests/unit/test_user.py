"""Tests for the User domain entity."""

from datetime import datetime

from src.domain.entities.user import User


def _user(**overrides) -> User:
    fields = {
        "email": "test@example.com",
        "password": "password123",
        "api_key_hash": "hash123",
    }
    fields.update(overrides)
    return User(**fields)


def test_defaults():
    user = _user()
    assert user.id is None
    assert user.email == "test@example.com"
    assert user.is_active is True
    assert isinstance(user.created_at, datetime)
    assert isinstance(user.updated_at, datetime)


def test_deactivate_flips_active_flag():
    user = _user()
    user.deactivate()
    assert user.is_active is False


def test_generate_api_key_is_unique():
    first = User.generate_api_key()
    second = User.generate_api_key()
    assert isinstance(first, str)
    assert first != second


def test_has_permission_defaults_to_false():
    assert _user().has_permission() is False


def test_repr_contains_identity():
    assert "test@example.com" in repr(_user())