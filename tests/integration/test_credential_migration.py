"""The migration that hashes credentials must keep existing users working."""

from collections.abc import Iterator

import pytest
from alembic.config import Config
from argon2 import PasswordHasher
from sqlalchemy import create_engine, make_url, text

from alembic import command
from src.infrastructure.repositories.api_key_repo_impl import APIKeyGen

BEFORE = "5648c308123e"
HASHED = "a3f1c7d92b40"


@pytest.fixture
def empty_database_url(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A second database, so that the shared one keeps its schema."""
    server = make_url(database_url).set(drivername="postgresql+psycopg2")
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("CREATE DATABASE migration_test"))
    url = server.set(database="migration_test").render_as_string(hide_password=False)
    monkeypatch.setenv("DB_URL", url)
    yield url
    with admin.connect() as conn:
        conn.execute(text("DROP DATABASE migration_test WITH (FORCE)"))
    admin.dispose()


def test_plaintext_credentials_are_hashed_in_place(empty_database_url: str) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, BEFORE)
    engine = create_engine(empty_database_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password, api_key_hash, is_active) "
                "VALUES (gen_random_uuid(), 'a@b.com', 'password123', 'sk_test_old', TRUE)"
            )
        )

    command.upgrade(config, HASHED)

    with engine.connect() as conn:
        row = conn.execute(text("SELECT password_hash, api_key_hash FROM users")).one()
    engine.dispose()
    assert PasswordHasher().verify(row.password_hash, "password123")
    assert row.api_key_hash == APIKeyGen("development").hash_key("sk_test_old")


def test_models_match_the_migrations(database_url: str) -> None:
    command.check(Config("alembic.ini"))
