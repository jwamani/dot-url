from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class LinkTarget:
    """Where a short link leads: all that a redirect needs to know."""

    link_id: UUID
    original_url: str
    expires_at: datetime | None = None

    def is_expired(self) -> bool:
        return self.expires_at is not None and datetime.now(UTC) > self.expires_at
