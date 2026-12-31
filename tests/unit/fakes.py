"""In-memory fakes for use cases unit tests.

These stand in for the repository and generator abstractions so use cases can
be exercised without a database or network access.
"""

import asyncio
from collections.abc import Sequence
from types import TracebackType
from uuid import UUID, uuid4

from src.application.interfaces import (
    AbstractUnitOfWork,
    IApiKeyGenRepository,
    IPasswordHasher,
    IShortLinkRepository,
    IUserRepository,
)
from src.application.interfaces.click_queue import IClickQueue
from src.application.interfaces.click_repository import IClickRepository
from src.application.interfaces.id_gen_repository import AbstractIdGenerator
from src.application.interfaces.link_cache import CachedLookup, ILinkCache
from src.application.pagination import LinkCursor
from src.domain.entities.click import Click
from src.domain.entities.link_target import LinkTarget
from src.domain.entities.short_link import ShortLink
from src.domain.entities.user import User
from src.domain.exceptions.link_exceptions import LinkAlreadyExistsError
from src.domain.exceptions.user_exceptions import EmailAlreadyExistsError


class FakeShortLinkRepository(IShortLinkRepository):
    def __init__(self, links: list[ShortLink] | None = None) -> None:
        self._by_code = {link.short_code: link for link in links or []}
        self.target_queries = 0
        for link in links or []:
            link.id = link.id or uuid4()

    async def create_link(self, link: ShortLink) -> ShortLink:
        if link.short_code in self._by_code:
            raise LinkAlreadyExistsError(link.short_code)
        link.id = uuid4()
        self._by_code[link.short_code] = link
        return link

    async def get_by_code(self, code: str) -> ShortLink | None:
        return self._by_code.get(code)

    async def get_target(self, code: str) -> LinkTarget | None:
        self.target_queries += 1
        await asyncio.sleep(0)  # Like a real query, let other tasks run.
        link = self._by_code.get(code)
        if link is None or not link.is_active:
            return None
        assert link.id is not None
        return LinkTarget(link.id, link.original_url, link.expires_at)

    async def list_by_user(
        self, user_id: UUID, limit: int, after: LinkCursor | None = None
    ) -> list[ShortLink]:
        raise NotImplementedError("Paging is tested on Postgres")

    async def delete_link(self, code: str) -> None:
        self._by_code.pop(code, None)


class FakeUserRepository(IUserRepository):
    def __init__(self, users: list[User] | None = None) -> None:
        self._by_email = {user.email: user for user in users or []}
        self._rows = list(users or [])

    async def create_user(self, user: User) -> User:
        if user.email in self._by_email:
            raise EmailAlreadyExistsError(user.email)
        user.id = uuid4()
        self._rows.append(user)
        self._by_email[user.email] = user
        return user

    async def get_user_by_email(self, email: str) -> User | None:
        return self._by_email.get(email)

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        return next((user for user in self._rows if user.id == user_id), None)

    async def get_user_by_api_key_hash(self, api_key_hash: str) -> User | None:
        return next((user for user in self._rows if user.api_key_hash == api_key_hash), None)

    async def update_user(self, user: User) -> User:
        for index, existing in enumerate(self._rows):
            if existing.id == user.id:
                self._rows[index] = user
                return user
        raise ValueError(f"User {user.id} not found")

    async def get_all(self) -> list[User]:
        return list(self._rows)


class FakeClickRepository(IClickRepository):
    def __init__(self) -> None:
        self.recorded: list[Click] = []

    async def record(self, clicks: Sequence[Click]) -> int:
        self.recorded.extend(clicks)
        return len(clicks)


class FakeUnitOfWork(AbstractUnitOfWork):
    def __init__(
        self,
        links: FakeShortLinkRepository | None = None,
        users: FakeUserRepository | None = None,
        clicks: FakeClickRepository | None = None,
    ) -> None:
        self.links = links or FakeShortLinkRepository()
        self.users = users or FakeUserRepository()
        self.clicks = clicks or FakeClickRepository()

    async def __aenter__(self) -> "FakeUnitOfWork":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class FakeIdGenerator(AbstractIdGenerator):
    def __init__(self, *codes: str) -> None:
        self._codes = iter(codes or ("abc123",))

    def generate(self, length: int = 6) -> str:
        return next(self._codes)


class FakeApiKeyGen(IApiKeyGenRepository):
    key = "sk_test_key"

    def generate(self, length: int = 32) -> str:
        return self.key

    def hash_key(self, api_key: str) -> str:
        return f"hash of {api_key}"

    def verify_key(self, api_key: str, hashed_key: str) -> bool:
        return self.hash_key(api_key) == hashed_key


class FakePasswordHasher(IPasswordHasher):
    async def hash(self, password: str) -> str:
        return f"hash of {password}"


class FakeLinkCache(ILinkCache):
    def __init__(self) -> None:
        self.entries: dict[str, CachedLookup] = {}

    async def get(self, code: str) -> CachedLookup | None:
        return self.entries.get(code)

    async def put(self, code: str, target: LinkTarget | None) -> None:
        if target is not None or code not in self.entries:
            self.entries[code] = CachedLookup(target)


class FakeClickQueue(IClickQueue):
    def __init__(self, accepts: bool = True) -> None:
        self.accepts = accepts
        self.queued: list[Click] = []

    async def add(self, click: Click) -> bool:
        if self.accepts:
            self.queued.append(click)
        return self.accepts
