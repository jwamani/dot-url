from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RateLimit:
    """Allow a burst of `allowed` requests, which refills evenly over `seconds`."""

    name: str
    allowed: int
    seconds: int


class IRateLimiter(ABC):
    @abstractmethod
    async def check(self, limit: RateLimit, who: str) -> None:
        """Count one request. Raises RateLimitExceededError if there were too many"""
