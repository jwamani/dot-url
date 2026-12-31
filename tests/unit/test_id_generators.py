"""Tests for the short-code id generators."""

from src.infrastructure.id_generation.base62_gen import Base62IdGenerator
from src.infrastructure.id_generation.nanoid_gen import ALPHABET, NanoidIdGenerator
from src.infrastructure.id_generation.secrets_gen import SecretsIdGenerator


def test_nanoid_default_length_and_charset() -> None:
    code = NanoidIdGenerator().generate()
    assert len(code) == 6
    assert set(code) <= set(ALPHABET)


def test_nanoid_respects_custom_length() -> None:
    assert len(NanoidIdGenerator().generate(10)) == 10


def test_base62_is_alphanumeric() -> None:
    code = Base62IdGenerator().generate()
    assert len(code) == 6
    assert code.isalnum()


def test_secrets_generator_length() -> None:
    assert len(SecretsIdGenerator().generate(12)) == 12
