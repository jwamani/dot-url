from abc import ABC, abstractmethod


class IPasswordHasher(ABC):
    @abstractmethod
    async def hash(self, password: str) -> str:
        """Hash a password for storage, without blocking the event loop."""
