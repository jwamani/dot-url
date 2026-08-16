"""Shared pytest fixtures for the dot-url test suite.

The fixture layering mirrors CLUB/c17-backend's test setup, but is
self-contained: it uses an in-memory SQLite database (via aiosqlite) instead
of requiring an external PostgreSQL test instance.

A single in-memory database is shared by the whole session through a
``StaticPool`` engine, and reset between tests by the autouse ``db_cleanup``
fixture.
"""

import os
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from dependency_injector import providers
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """Ensure required env vars are set before the application is imported.

    ``Settings`` is instantiated at import time inside ``src.main``, so the
    environment must be configured before the app module is loaded. Existing
    values are never overridden.
    """
    os.environ["DB_URL"] = TEST_DATABASE_URL
    os.environ.setdefault("ENVIRONMENT", "development")
    os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
    return TEST_DATABASE_URL


@pytest_asyncio.fixture(scope="session")
async def db_engine(test_database_url: str) -> AsyncIterator[AsyncEngine]:
    """Async SQLAlchemy engine for the in-memory test database."""
    engine = create_async_engine(
        test_database_url,
        echo=False,
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )

    from src.infrastructure.models import link_count, short_link, user  # noqa: F401
    from src.infrastructure.database.base import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Session factory bound to the test database engine."""
    return async_sessionmaker(
        db_engine,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )


@pytest_asyncio.fixture(scope="session")
async def app(session_factory: async_sessionmaker[AsyncSession]):
    """FastAPI app with the DI container overridden to use the test database."""
    from src.main import app as fastapi_app
    from src.main import container

    container.session_factory.override(providers.Object(session_factory))

    try:
        yield fastapi_app
    finally:
        container.session_factory.reset_override()


@pytest_asyncio.fixture(autouse=True)
async def db_cleanup(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """Delete all rows after each test so tests stay isolated."""
    yield

    from src.infrastructure.database.base import Base

    async with db_engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())


@pytest_asyncio.fixture
async def api_client(app) -> AsyncIterator[httpx.AsyncClient]:
    """Async HTTP client against the FastAPI ASGI app."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest_asyncio.fixture
async def db_session(session_factory) -> AsyncIterator[AsyncSession]:
    """Fresh session for direct repository access within a single test."""
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def user_factory(session_factory):
    """Insert a user directly into the test DB and return the created entity."""

    from src.domain.entities.user import User
    from src.infrastructure.repositories.user_repository import UserRepository

    async def _create(**overrides) -> User:
        fields = {
            "email": f"user_{uuid4().hex[:12]}@example.com",
            "password": "password123!",
            "api_key_hash": f"hash_{uuid4().hex[:12]}",
        }
        fields.update(overrides)

        async with session_factory() as session:
            repo = UserRepository(session)
            # Build User with explicit, type-normalized args so mypy/Pylance
            # doesn't infer a narrow dict[str,str] for `fields`.
            uid = fields.get("id")
            if isinstance(uid, str):
                try:
                    from uuid import UUID as _UUID

                    uid = _UUID(uid)
                except Exception:
                    uid = None

            is_active_val = fields.get("is_active", True)
            is_active_val = bool(is_active_val)

            created_at = fields.get("created_at")
            updated_at = fields.get("updated_at")

            # Normalize possible string timestamps to datetime objects
            if isinstance(created_at, str):
                try:
                    from datetime import datetime as _dt

                    created_at = _dt.fromisoformat(created_at)
                except Exception:
                    created_at = None

            if isinstance(updated_at, str):
                try:
                    from datetime import datetime as _dt

                    updated_at = _dt.fromisoformat(updated_at)
                except Exception:
                    updated_at = None

            user_obj = User(
                email=fields["email"],
                password=fields["password"],
                api_key_hash=fields["api_key_hash"],
                is_active=is_active_val,
                created_at=created_at,
                updated_at=updated_at,
                id=uid,
            )

            user = await repo.create_user(user_obj)
            await session.commit()
            return user

    return _create


@pytest_asyncio.fixture
async def link_factory(session_factory, user_factory):
    """Insert a short link directly into the test DB and return the created entity."""

    from src.domain.entities.short_link import ShortLink
    from src.infrastructure.repositories.link_repository import ShortLinkRepository

    async def _create(user_id=None, **overrides) -> ShortLink:
        fields = {
            "user_id": user_id,
            "scode": f"code{uuid4().hex[:6]}",
            "original_url": "https://example.com",
            "click_count": 0,
            "created_at": None,
            "expires_at": None,
        }
        fields.update(overrides)

        async with session_factory() as session:
            repo = ShortLinkRepository(session)
            link = await repo.create_link(ShortLink(**fields))
            await session.commit()
            return link

    return _create