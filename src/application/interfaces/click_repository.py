from abc import ABC, abstractmethod
from collections.abc import Sequence

from src.domain.entities.click import Click


class IClickRepository(ABC):
    @abstractmethod
    async def record(self, clicks: Sequence[Click]) -> int:
        """Store clicks and add them to their links' totals. Return how many were new.

        Clicks that are already stored, or whose link no longer exists, are ignored.
        """
