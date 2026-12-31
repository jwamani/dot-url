"""Tests for the CreateUser use case."""

import pytest

from src.application.dtos.user_dtos import CreateUserRequest
from src.application.use_cases.create_user import CreateUser
from src.domain.entities.user import User
from src.domain.exceptions.user_exceptions import EmailAlreadyExistsError
from tests.unit.fakes import FakeApiKeyGen, FakePasswordHasher, FakeUnitOfWork, FakeUserRepository


async def test_create_user_success() -> None:
    uow = FakeUnitOfWork()
    usecase = CreateUser(uow, FakeApiKeyGen(), FakePasswordHasher())
    response = await usecase.execute(CreateUserRequest(email="a@b.com", password="password123"))

    assert response.email == "a@b.com"
    assert response.api_key == "sk_test_key"
    assert response.is_active is True
    assert response.id

    [stored] = await uow.users.get_all()
    assert stored.password_hash == "hash of password123"
    assert stored.api_key_hash == "hash of sk_test_key"


async def test_create_user_duplicate_email_raises() -> None:
    existing = User(
        email="a@b.com",
        password_hash="password123",
        api_key_hash="existing",
    )
    uow = FakeUnitOfWork(users=FakeUserRepository([existing]))

    with pytest.raises(EmailAlreadyExistsError):
        await CreateUser(uow, FakeApiKeyGen(), FakePasswordHasher()).execute(
            CreateUserRequest(email="a@b.com", password="password123")
        )
