import asyncio

from argon2 import PasswordHasher

from src.application.interfaces.password_hasher import IPasswordHasher

# Each hash uses 64 MiB by design, so this also caps the memory a burst of signups can take.
MAX_CONCURRENT_HASHES = 4


class Argon2PasswordHasher(IPasswordHasher):
    def __init__(self) -> None:
        self._hasher = PasswordHasher()
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_HASHES)

    async def hash(self, password: str) -> str:
        async with self._slots:
            return await asyncio.to_thread(self._hasher.hash, password)
