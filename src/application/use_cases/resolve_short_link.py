from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.application.link_lookup import LinkLookup
from src.domain.entities.link_target import LinkTarget
from src.domain.exceptions.link_exceptions import LinkExpiredError, LinkNotFoundError


class ResolveShortLink:
    def __init__(self, uow: AbstractUnitOfWork, lookup: LinkLookup) -> None:
        self._uow = uow
        self._lookup = lookup

    async def execute(self, code: str) -> LinkTarget:
        target = await self._lookup.find(code)
        if target is None:
            raise LinkNotFoundError(f"Link '{code}' not found")
        # Checked on every request, so a cached link stops working the moment it expires.
        if target.is_expired():
            raise LinkExpiredError(f"Link '{code}' has expired")
        async with self._uow as uow:
            await uow.links.increment_clicks(code)
            await uow.commit()
        return target
