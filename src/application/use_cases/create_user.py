from src.application.dtos.user_dtos import CreateUserRequest, UserResponse
from src.application.interfaces import AbstractUnitOfWork, IApiKeyGenRepository, IPasswordHasher
from src.domain.entities.user import User


class CreateUser:
    def __init__(
        self,
        uow: AbstractUnitOfWork,
        api_key_generator: IApiKeyGenRepository,
        password_hasher: IPasswordHasher,
    ) -> None:
        self._uow = uow
        self._api_key_generator = api_key_generator
        self._password_hasher = password_hasher

    async def execute(self, request: CreateUserRequest) -> UserResponse:
        api_key = self._api_key_generator.generate()
        user = User(
            email=request.email,
            # Hashed before the transaction opens: it is slow on purpose, and would
            # otherwise hold a database connection the whole time.
            password_hash=await self._password_hasher.hash(request.password),
            api_key_hash=self._api_key_generator.hash_key(api_key),
        )
        async with self._uow as uow:
            created_user = await uow.users.create_user(user)
            await uow.commit()

        return UserResponse(
            id=str(created_user.id) if created_user.id else "",
            email=created_user.email,
            api_key=api_key,
            is_active=created_user.is_active,
            created_at=created_user.created_at.isoformat(),
            updated_at=created_user.updated_at.isoformat(),
        )
