from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Click:
    """One visit to a short link.

    The id is chosen when the visit happens, so a click that is delivered twice is still
    recognised as the same one.
    """

    id: UUID
    link_id: UUID
    clicked_at: datetime
    ip_hash: str | None = None
    user_agent: str | None = None
