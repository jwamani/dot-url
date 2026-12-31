"""Fixtures for tests that run against real, disposable Postgres and Redis containers.

The database is migrated with Alembic, so the tests exercise the schema that is
deployed. The containers are always new: the cleanup below must never be able to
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
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from alembic import command
from src.application.click_writer import ClickWriter
from src.domain.entities.short_link import ShortLink
from src.domain.entities.user import User
from src.infrastructure.cache.connection import create_redis
from src.infrastructure.clicks.redis_click_consumer import RedisClickConsumer
from src.infrastructure.database.unit_of_work import UnitOfWork
from src.infrastructure.limits.bulkhead import Bulkhead
from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.repositories.link_repository import ShortLinkRepository
from src.infrastructure.repositories.user_repository import UserRepository

UserFactory = Callable[[], Awaitable[User]]


class LinkFactory(Protocol):
    async def __call__(self, expires_at: datetime | None = None) -> ShortLink: ...


def unit_of_work(sessions: Callable[[], AsyncSession], metrics: Metrics) -> UnitOfWork:
    bulkhead = Bulkhead("database", metrics, running=15, waiting=35, max_wait=1)
    return UnitOfWork(sessions, metrics, bulkhead)


def _override_setting(env: pytest.MonkeyPatch, name: str, value: str) -> None:
    # Remove any spelling already set: settings names are case-insensitive.
    for existing in [key for key in os.environ if key.lower() == name.lower()]:
        env.delenv(existing)
    env.setenv(name, value)


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    """Start Redis and point the application's settings at it."""
    container = RedisContainer("redis:8-alpine")
    with container, pytest.MonkeyPatch.context() as env:
        url = f"redis://{container.get_container_host_ip()}:{container.get_exposed_port(6379)}/0"
        _override_setting(env, "REDIS_URL", url)
        yield url


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Start Postgres, point the application's settings at it and migrate it."""
    # Durability is irrelevant for throwaway data, and turning it off is faster.
    container = PostgresContainer("postgres:18-alpine", driver="asyncpg").with_command(
        "postgres -c fsync=off -c synchronous_commit=off"
    )
    with container, pytest.MonkeyPatch.context() as env:
        url = container.get_connection_url()
        _override_setting(env, "DB_URL", url)
        command.upgrade(Config("alembic.ini"), "head")
        yield url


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


@pytest.fixture(scope="session")
async def db_engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False)


@pytest.fixture(scope="session")
def app(session_factory: async_sessionmaker[AsyncSession], redis_url: str) -> Iterator[FastAPI]:
    """The application, using the test database and the test cache."""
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
async def empty_redis(redis_url: str) -> None:
    """Forget cached links, queued clicks and used-up rate limits of earlier tests."""
    redis = create_redis(redis_url, timeout=5)
    await redis.flushdb()
    await redis.aclose()


@pytest.fixture
async def write_clicks(
    app: FastAPI, redis_url: str, empty_redis: None
) -> AsyncIterator[Callable[[], Awaitable[None]]]:
    """Do the click worker's job until the queue is empty."""
    from src.main import container

    redis = create_redis(redis_url, timeout=5)
    consumer = RedisClickConsumer(redis, name="test")
    await consumer.prepare()
    writer = ClickWriter(consumer, container.uow)

    async def write_all() -> None:
        while await consumer.queue_length():
            await writer.write_batch()

    yield write_all
    await redis.aclose()


@pytest.fixture
async def api_client(app: FastAPI, empty_redis: None) -> AsyncIterator[httpx.AsyncClient]:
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
