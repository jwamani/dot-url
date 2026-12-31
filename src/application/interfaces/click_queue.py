from abc import ABC, abstractmethod
from collections.abc import Sequence

from src.domain.entities.click import Click


class IClickQueue(ABC):
    @abstractmethod
    async def add(self, click: Click) -> bool:
        """Queue a click. Return False if the queue is full or did not confirm it"""


class IClickConsumer(ABC):
    """Delivers every queued click at least once."""

    @abstractmethod
    async def read(self) -> Sequence[Click]:
        """Wait briefly for clicks. Returns the same ones again until they are acknowledged"""

    @abstractmethod
    async def acknowledge(self) -> None:
        """Remove the clicks of the last read from the queue"""
