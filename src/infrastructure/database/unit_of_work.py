from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.repositories.click_repository import ClickRepository
from src.infrastructure.repositories.link_repository import ShortLinkRepository
from src.infrastructure.repositories.user_repository import UserRepository


class UnitOfWork(AbstractUnitOfWork):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], metrics: Metrics) -> None:
        self._metrics = metrics
        self._session: AsyncSession = session_factory()

    async def __aenter__(self) -> AbstractUnitOfWork:
        # The first query would take a connection anyway. Taking it here separates waiting
        # for the pool from running the query.
        try:
            with self._metrics.time_db("acquire"):
                await self._session.connection()
        except BaseException:
            await self._session.close()
            raise
        self.links = ShortLinkRepository(self._session)
        self.clicks = ClickRepository(self._session)
        self.users = UserRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if exc_type is not None:
                await self.rollback()
            else:
                await self.commit()
        finally:
            await self._session.close()

    async def commit(self) -> None:
        # Leaving the block commits again after an explicit commit; that one does no work.
        if self._session.in_transaction():
            with self._metrics.time_db("commit"):
                await self._session.commit()

    async def rollback(self) -> None:
        with self._metrics.time_db("rollback"):
            await self._session.rollback()
