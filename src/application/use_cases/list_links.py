from uuid import UUID

from src.application.dtos.link_dtos import LinkPage, ShortLinkResponse
from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.application.pagination import LinkCursor


class ListLinks:
    def __init__(self, uow: AbstractUnitOfWork) -> None:
        self._uow = uow

    async def execute(self, user_id: UUID, limit: int, cursor: str | None = None) -> LinkPage:
        """Return the user's links, newest first."""
        after = LinkCursor.decode(cursor) if cursor is not None else None
        async with self._uow as uow:
            # One more than asked for, to know whether there is a next page without counting.
            links = await uow.links.list_by_user(user_id, limit + 1, after)
        page = links[:limit]
        next_cursor = None
        if len(links) > limit and page[-1].id is not None:
            next_cursor = LinkCursor(page[-1].created_at, page[-1].id).encode()
        return LinkPage(
            links=[ShortLinkResponse.from_entity(link) for link in page], next_cursor=next_cursor
        )
