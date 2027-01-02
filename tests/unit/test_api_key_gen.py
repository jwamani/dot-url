"""Tests for the API key generator."""

from src.infrastructure.repositories.api_key_repo_impl import APIKeyGen


def test_generate_uses_test_prefix_outside_production() -> None:
    key = APIKeyGen("development").generate()
    assert key.startswith("sk_test_")
    assert len(key) > len("sk_test_")


def test_generate_uses_live_prefix_in_production() -> None:
    assert APIKeyGen("production").generate().startswith("sk_live_")


def test_hash_key_is_deterministic() -> None:
    gen = APIKeyGen("development")
    assert gen.hash_key("sk_test_abc") == gen.hash_key("sk_test_abc")


def test_different_keys_have_different_hashes() -> None:
    gen = APIKeyGen("development")
    assert gen.hash_key("sk_test_abc") != gen.hash_key("sk_test_other")
