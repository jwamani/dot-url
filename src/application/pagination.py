import binascii
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.domain.exceptions.link_exceptions import InvalidCursorError


@dataclass(frozen=True, slots=True)
class LinkCursor:
    """The last link of a page. The next page starts after it.

    Two links can be created at the same moment, so the id decides between them.
    """

    created_at: datetime
    link_id: UUID

    def encode(self) -> str:
        """Hide the parts, so that clients pass it back unchanged and we may change it later."""
        return urlsafe_b64encode(f"{self.created_at.isoformat()} {self.link_id}".encode()).decode()

    @classmethod
    def decode(cls, value: str) -> "LinkCursor":
        try:
            created_at, link_id = urlsafe_b64decode(value).decode().split(" ")
            cursor = cls(datetime.fromisoformat(created_at), UUID(link_id))
        except (ValueError, binascii.Error) as error:
            raise InvalidCursorError from error
        if cursor.created_at.tzinfo is None:
            raise InvalidCursorError
        return cursor
