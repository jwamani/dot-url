"""Fixtures for tests that run against a real, disposable Postgres.

The container is migrated with Alembic, so the tests exercise the schema that is
deployed. It is always a new container: the cleanup below must never be able to
reach a developer's own database.
"""

import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import datetime
from typing import Protocol
from uuid import uuid4

import httpx
import pytest
from alembic.config import Config
from dependency_injector import providers
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from testcontainers.community.postgres import PostgresContainer

from alembic import command
from src.domain.entities.short_link import ShortLink
from src.domain.entities.user import User
from src.infrastructure.repositories.link_repository import ShortLinkRepository
from src.infrastructure.repositories.user_repository import UserRepository

UserFactory = Callable[[], Awaitable[User]]


class LinkFactory(Protocol):
    async def __call__(self, expires_at: datetime | None = None) -> ShortLink: ...


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Start Postgres, point the application's settings at it and migrate it."""
    # Durability is irrelevant for throwaway data, and turning it off is faster.
    container = PostgresContainer("postgres:18-alpine", driver="asyncpg").with_command(
        "postgres -c fsync=off -c synchronous_commit=off"
    )
    with container, pytest.MonkeyPatch.context() as env:
        url = container.get_connection_url()
        # Remove any spelling already set: settings names are case-insensitive.
        for name in [name for name in os.environ if name.lower() == "db_url"]:
            env.delenv(name)
        env.setenv("DB_URL", url)
        command.upgrade(Config("alembic.ini"), "head")
        yield url


@pytest.fixture(scope="session")
async def db_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture(scope="session")
def app(session_factory: async_sessionmaker[AsyncSession]) -> Iterator[FastAPI]:
    """The application, with its sessions bound to the test database."""
    # Imported late: src.main reads the settings when it is imported.
    from src.main import app as fastapi_app
    from src.main import container

    with container.session_factory.override(providers.Object(session_factory)):
        yield fastapi_app


@pytest.fixture(autouse=True)
async def db_cleanup(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """Empty every table after each test so that tests stay isolated."""
    yield
    async with db_engine.begin() as conn:
        await conn.execute(text("TRUNCATE users, short_links, link_clicks"))


@pytest.fixture
async def api_client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest.fixture
def user_factory(session_factory: async_sessionmaker[AsyncSession]) -> UserFactory:
    """Insert a user with unique credentials."""

    async def create() -> User:
        unique = uuid4().hex
        async with session_factory.begin() as session:
            return await UserRepository(session).create_user(
                User(
                    email=f"user_{unique}@example.com",
                    password_hash="password123!",
                    api_key_hash=f"hash_{unique}",
                )
            )

    return create


@pytest.fixture
def link_factory(session_factory: async_sessionmaker[AsyncSession]) -> LinkFactory:
    """Insert a short link with a unique code."""

    async def create(expires_at: datetime | None = None) -> ShortLink:
        async with session_factory.begin() as session:
            return await ShortLinkRepository(session).create_link(
                ShortLink(
                    user_id=None,
                    scode=uuid4().hex[:10],
                    original_url="https://example.com",
                    click_count=0,
                    created_at=None,
                    expires_at=expires_at,
                )
            )

    return create
