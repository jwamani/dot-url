"""Tests for the API key generator."""

import pytest

from src.infrastructure.repositories.api_key_repo_impl import APIKeyGen


def test_generate_uses_test_prefix_outside_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setenv("ENVIRONMENT", "development")
    key = APIKeyGen().generate()
    assert key.startswith("sk_test_")
    assert len(key) > len("sk_test_")


def test_generate_uses_live_prefix_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert APIKeyGen().generate().startswith("sk_live_")


def test_hash_key_is_deterministic() -> None:
    gen = APIKeyGen()
    assert gen.hash_key("sk_test_abc") == gen.hash_key("sk_test_abc")


def test_verify_key_roundtrip() -> None:
    gen = APIKeyGen()
    key = "sk_test_abc"
    hashed = gen.hash_key(key)
    assert gen.verify_key(key, hashed) is True
    assert gen.verify_key("sk_test_other", hashed) is False
