"""Tests for the CreateUser use case."""

import pytest

from src.application.dtos.user_dtos import CreateUserRequest
from src.application.use_cases.create_user import CreateUser
from src.domain.entities.user import User
from src.domain.exceptions.user_exceptions import EmailAlreadyExistsError

from fakes import FakeApiKeyGen, FakeUnitOfWork, FakeUserRepository


async def test_create_user_success():
    usecase = CreateUser(FakeUnitOfWork(), FakeApiKeyGen())
    response = await usecase.execute(
        CreateUserRequest(email="a@b.com", password="password123")
    )

    assert response.email == "a@b.com"
    assert response.api_key == "sk_test_key"
    assert response.is_active is True
    assert response.id


async def test_create_user_duplicate_email_raises():
    existing = User(
        email="a@b.com",
        password="password123",
        api_key_hash="existing",
    )
    uow = FakeUnitOfWork(users=FakeUserRepository([existing]))

    with pytest.raises(EmailAlreadyExistsError):
        await CreateUser(uow, FakeApiKeyGen()).execute(
            CreateUserRequest(email="a@b.com", password="password123")
        )