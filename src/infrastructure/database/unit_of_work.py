import asyncio
from collections.abc import Callable
from types import TracebackType

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.domain.exceptions.limit_exceptions import ServiceUnavailableError
from src.infrastructure.limits.bulkhead import Bulkhead
from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.repositories.click_repository import ClickRepository
from src.infrastructure.repositories.link_repository import ShortLinkRepository
from src.infrastructure.repositories.user_repository import UserRepository

CONNECTION_TIMEOUT_SECONDS = 2.0

# Postgres stopped the query at its time limit, or is starting or stopping.
_UNAVAILABLE = frozenset({"57014", "57P01", "57P02", "57P03"})


def _is_unavailable(error: BaseException) -> bool:
    """Tell a database that is slow or gone from a query that is wrong."""
    if isinstance(error, DBAPIError):
        return error.connection_invalidated or (
            getattr(error.orig, "sqlstate", None) in _UNAVAILABLE
        )
    # Timeouts and refused connections. TimeoutError is an OSError too.
    return isinstance(error, OSError)


class UnitOfWork(AbstractUnitOfWork):
    def __init__(
        self,
        session_factory: Callable[[], AsyncSession],
        metrics: Metrics,
        bulkhead: Bulkhead,
    ) -> None:
        self._metrics = metrics
        self._bulkhead = bulkhead
        self._session: AsyncSession = session_factory()

    async def __aenter__(self) -> AbstractUnitOfWork:
        # The first query would take a connection anyway. Taking it here separates waiting
        # for the pool from running the query.
        with self._metrics.time_db("acquire"):
            await self._bulkhead.acquire()
            try:
                # Checking an old connection and opening a new one have time limits of their own,
                # but on a frozen server they add up: close, connect, and try again.
                async with asyncio.timeout(CONNECTION_TIMEOUT_SECONDS):
                    await self._session.connection()
            except BaseException as error:
                await self._finish(error)
                if _is_unavailable(error):
                    raise ServiceUnavailableError("No database connection") from error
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
        error = exc
        try:
            if error is None:
                await self.commit()
        except BaseException as commit_error:
            error = commit_error
            raise
        finally:
            await self._finish(error)
        if error is not None and _is_unavailable(error):
            raise ServiceUnavailableError("The database did not answer") from error

    async def _finish(self, error: BaseException | None) -> None:
        """Return the connection, or drop it if it may never answer again."""
        try:
            if error is None:
                await self._session.close()
            elif isinstance(error, OSError):
                await self._session.invalidate()
            else:
                await self.rollback()
                await self._session.close()
        finally:
            self._bulkhead.release()

    async def commit(self) -> None:
        # Leaving the block commits again after an explicit commit; that one does no work.
        if self._session.in_transaction():
            with self._metrics.time_db("commit"):
                await self._session.commit()

    async def rollback(self) -> None:
        with self._metrics.time_db("rollback"):
            await self._session.rollback()
