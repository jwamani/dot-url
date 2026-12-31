from uuid import UUID

from src.application.interfaces import AbstractUnitOfWork, IApiKeyGenRepository
from src.domain.exceptions.user_exceptions import InvalidApiKeyError


class AuthenticateUser:
    def __init__(self, uow: AbstractUnitOfWork, api_keys: IApiKeyGenRepository) -> None:
        self._uow = uow
        self._api_keys = api_keys

    async def execute(self, api_key: str) -> UUID:
        """Return the id of the active user who owns the key."""
        async with self._uow as uow:
            user = await uow.users.get_user_by_api_key_hash(self._api_keys.hash_key(api_key))
        if user is None or user.id is None or not user.is_active:
            raise InvalidApiKeyError
        return user.id
