import asyncio
from collections.abc import Callable

from src.application.interfaces.link_cache import ILinkCache
from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.domain.entities.link_target import LinkTarget
from src.domain.short_code import is_valid_code


class LinkLookup:
    """Finds where a code leads, from the cache if possible.

    One instance is shared by all requests, so that simultaneous lookups of the same uncached
    code wait for a single query. Otherwise, a popular link would send every waiting request to
    the database each time its cache entry expired.
    """

    def __init__(self, uow_factory: Callable[[], AbstractUnitOfWork], cache: ILinkCache) -> None:
        self._uow_factory = uow_factory
        self._cache = cache
        # dictionary of lookup tasks that are currently loading a code from the database. The task
        # is removed when it completes, so that a new one is created on the next request.
        self._loading: dict[str, asyncio.Task[LinkTarget | None]] = {}

    async def find(self, code: str) -> LinkTarget | None:
        # Impossible codes would only fill the cache with nonsense.
        if not is_valid_code(code):
            return None
        cached = await self._cache.get(code)
        if cached is not None:
            return cached.target

        task = self._loading.get(code)
        if task is None:
            # this task is not awaited, so that it can continue even if the client disconnects. The
            # result is awaited below, so that the client gets it when it is ready.
            task = asyncio.create_task(self._load(code))
            self._loading[code] = task
            task.add_done_callback(lambda _: self._loading.pop(code, None))
        # Shielded: one client disconnecting must not cancel the query for the others.
        return await asyncio.shield(task)

    async def _load(self, code: str) -> LinkTarget | None:
        async with self._uow_factory() as uow:
            target = await uow.links.get_target(code)
        await self._cache.put(code, target)
        return target
