from uuid import UUID

from src.application.dtos.link_dtos import ShortLinkResponse
from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.domain.exceptions.link_exceptions import LinkNotFoundError


class GetLinkStats:
    def __init__(self, uow: AbstractUnitOfWork) -> None:
        self._uow = uow

    async def execute(self, code: str, user_id: UUID) -> ShortLinkResponse:
        async with self._uow as uow:
            link = await uow.links.get_by_code(code)
            # Someone else's link looks the same as a missing one, so codes cannot be probed.
            if link is None or link.user_id != user_id:
                raise LinkNotFoundError(f"Link '{code}' not found")
        return ShortLinkResponse(
            id=str(link.id) if link.id is not None else "",
            user_id=str(link.user_id) if link.user_id is not None else None,
            original_url=link.original_url,
            short_code=link.short_code,
            click_count=link.click_count,
            expires_at=link.expires_at,
            created_at=link.created_at,
        )
