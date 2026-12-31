"""Refusals that are about load, not about the request itself. Trying again later may work."""


class RateLimitExceededError(Exception):
    def __init__(self, retry_after: float) -> None:
        self.retry_after = retry_after
        super().__init__(f"Too many requests, try again in {retry_after:.0f} s")


class ServiceUnavailableError(Exception):
    """Something the request needs is too busy, too slow or down."""
