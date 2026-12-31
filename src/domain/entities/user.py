from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import UUID


class User:
    def __init__(
        self,
        email: str,
        password: str,
        api_key_hash: str,
        created_at: datetime | None = None,
        is_active: bool = True,
        updated_at: datetime | None = None,
        id: UUID | None = None,
    ) -> None:
        self.id = id
        self.email = email
        self.password = password
        self.api_key_hash = api_key_hash
        self.is_active = is_active
        self.created_at = created_at or datetime.now(UTC)
        self.updated_at = updated_at or datetime.now(UTC)

    def deactivate(self) -> None:
        """Deactivate the user account."""
        self.is_active = False
        self.updated_at = datetime.now(UTC)

    @staticmethod
    def generate_api_key() -> str:
        return token_urlsafe(32)

    def has_permission(self) -> bool:
        return False

    def __repr__(self) -> str:
        return f"<User(id={self.id}, email={self.email}, is_active={self.is_active})>"
