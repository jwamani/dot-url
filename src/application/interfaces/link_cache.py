from abc import ABC, abstractmethod
from dataclasses import dataclass

from src.domain.entities.link_target import LinkTarget


@dataclass(frozen=True, slots=True)
class CachedLookup:
    """A remembered answer. A target of None means that no such link exists."""

    target: LinkTarget | None


class ILinkCache(ABC):
    """Remembers link lookups. It is only an optimisation: failures look like an empty cache."""

    @abstractmethod
    async def get(self, code: str) -> CachedLookup | None:
        """Return the remembered answer, or None if there is none"""

    @abstractmethod
    async def put(self, code: str, target: LinkTarget | None) -> None:
        """Remember an answer. A missing link never replaces one that is known to exist"""
