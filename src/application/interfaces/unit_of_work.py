from abc import ABC, abstractmethod
from types import TracebackType

from src.application.interfaces.click_repository import IClickRepository
from src.application.interfaces.link_repository import IShortLinkRepository
from src.application.interfaces.user_repository import IUserRepository


class AbstractUnitOfWork(ABC):
    users: "IUserRepository"
    links: "IShortLinkRepository"
    clicks: "IClickRepository"

    @abstractmethod
    async def __aenter__(self) -> "AbstractUnitOfWork": ...

    @abstractmethod
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    @abstractmethod
    async def commit(self) -> None: ...

    @abstractmethod
    async def rollback(self) -> None: ...
