from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.interfaces.user_repository import IUserRepository
from src.domain.entities.user import User
from src.domain.exceptions.user_exceptions import EmailAlreadyExistsError
from src.infrastructure.models.user import User as UserModel


def _to_entity(model: UserModel) -> User:
    return User(
        id=model.id,
        email=model.email,
        password_hash=model.password_hash,
        api_key_hash=model.api_key_hash,
        is_active=model.is_active,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class UserRepository(IUserRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_user(self, user: User) -> User:
        # The unique index decides: checking first would let two simultaneous signups through.
        model = await self._session.scalar(
            insert(UserModel)
            .values(
                email=user.email,
                password_hash=user.password_hash,
                api_key_hash=user.api_key_hash,
                is_active=user.is_active,
            )
            .on_conflict_do_nothing(index_elements=[UserModel.email])
            .returning(UserModel)
        )
        if model is None:
            raise EmailAlreadyExistsError(user.email)
        return _to_entity(model)

    async def get_user_by_email(self, email: str) -> User | None:
        result = await self._session.execute(select(UserModel).where(UserModel.email == email))
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return _to_entity(model)

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        model = await self._session.get(UserModel, user_id)
        if model is None:
            return None
        return _to_entity(model)

    async def get_user_by_api_key_hash(self, api_key_hash: str) -> User | None:
        result = await self._session.execute(
            select(UserModel).where(UserModel.api_key_hash == api_key_hash)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return _to_entity(model)

    async def update_user(self, user: User) -> User:
        model = await self._session.get(UserModel, user.id)
        if model is None:
            raise ValueError(f"User {user.id} not found")
        model.email = user.email
        model.password_hash = user.password_hash
        model.api_key_hash = user.api_key_hash
        model.is_active = user.is_active
        await self._session.flush()
        await self._session.refresh(model)
        return _to_entity(model)

    async def get_all(self) -> list[User]:
        result = await self._session.execute(select(UserModel))
        models = result.scalars().all()
        return [_to_entity(m) for m in models]
