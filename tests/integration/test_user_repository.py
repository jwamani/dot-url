"""Integration tests for the User repository against the test database."""

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.user import User
from src.domain.exceptions.user_exceptions import EmailAlreadyExistsError
from src.infrastructure.repositories.user_repository import UserRepository


async def test_create_user(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    created = await repo.create_user(
        User(email="a@b.com", password_hash="password123", api_key_hash="hash-a")
    )
    await db_session.commit()

    assert created.id is not None
    assert created.email == "a@b.com"
    assert created.is_active is True


async def test_get_user_by_email(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    await repo.create_user(
        User(email="a@b.com", password_hash="password123", api_key_hash="hash-a")
    )
    await db_session.commit()

    found = await repo.get_user_by_email("a@b.com")
    assert found is not None
    assert found.email == "a@b.com"


async def test_get_user_by_email_not_found(db_session: AsyncSession) -> None:
    found = await UserRepository(db_session).get_user_by_email("missing@b.com")
    assert found is None


async def test_get_user_by_id(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    created = await repo.create_user(
        User(email="a@b.com", password_hash="password123", api_key_hash="hash-a")
    )
    await db_session.commit()

    # created.id can be Optional; assert it's present before use
    assert created.id is not None
    found = await repo.get_user_by_id(created.id)
    assert found is not None
    assert found.id == created.id


async def test_get_user_by_id_not_found(db_session: AsyncSession) -> None:
    found = await UserRepository(db_session).get_user_by_id(uuid4())
    assert found is None


async def test_get_user_by_api_key_hash(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    await repo.create_user(
        User(email="a@b.com", password_hash="password123", api_key_hash="api-123")
    )
    await db_session.commit()

    found = await repo.get_user_by_api_key_hash("api-123")
    assert found is not None
    assert found.api_key_hash == "api-123"


async def test_get_user_by_api_key_hash_not_found(db_session: AsyncSession) -> None:
    found = await UserRepository(db_session).get_user_by_api_key_hash("missing")
    assert found is None


async def test_update_user(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    created = await repo.create_user(
        User(email="a@b.com", password_hash="password123", api_key_hash="hash-a")
    )
    await db_session.commit()

    updated_entity = User(
        id=created.id,
        email="b@b.com",
        password_hash="new-password123",
        api_key_hash="hash-b",
        is_active=False,
    )
    result = await repo.update_user(updated_entity)
    await db_session.commit()

    assert result.email == "b@b.com"
    assert result.is_active is False

    assert created.id is not None
    persisted = await repo.get_user_by_id(created.id)
    assert persisted is not None
    assert persisted.email == "b@b.com"


async def test_get_all(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    await repo.create_user(
        User(email="a@b.com", password_hash="password123", api_key_hash="hash-a")
    )
    await repo.create_user(
        User(email="b@b.com", password_hash="password123", api_key_hash="hash-b")
    )
    await db_session.commit()

    emails = {user.email for user in await repo.get_all()}
    assert emails == {"a@b.com", "b@b.com"}


async def test_duplicate_email_is_rejected(db_session: AsyncSession) -> None:
    repo = UserRepository(db_session)
    await repo.create_user(
        User(email="a@b.com", password_hash="password123", api_key_hash="hash-a")
    )
    await db_session.commit()

    with pytest.raises(EmailAlreadyExistsError):
        await repo.create_user(
            User(email="a@b.com", password_hash="password123", api_key_hash="hash-b")
        )
