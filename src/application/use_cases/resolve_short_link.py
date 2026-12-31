from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.domain.entities.short_link import ShortLink
from src.domain.exceptions.link_exceptions import LinkExpiredError, LinkNotFoundError


class ResolveShortLink:
    def __init__(self, uow: AbstractUnitOfWork) -> None:
        self._uow = uow

    async def execute(self, code: str) -> ShortLink:
        async with self._uow as uow:
            link = await uow.links.get_by_code(code)
            if link is None or not link.is_active:
                raise LinkNotFoundError(f"Link '{code}' not found")
            if link.is_expired():
                raise LinkExpiredError(f"Link '{code}' has expired")
            await uow.links.increment_clicks(code)
            await uow.commit()
        return link
