import asyncio

from argon2 import PasswordHasher

from src.application.interfaces.password_hasher import IPasswordHasher
from src.infrastructure.limits.bulkhead import Bulkhead


class Argon2PasswordHasher(IPasswordHasher):
    def __init__(self, bulkhead: Bulkhead) -> None:
        self._hasher = PasswordHasher()
        self._bulkhead = bulkhead

    async def hash(self, password: str) -> str:
        async with self._bulkhead.slot():
            return await asyncio.to_thread(self._hasher.hash, password)
