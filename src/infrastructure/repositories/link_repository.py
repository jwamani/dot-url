from uuid import UUID

from sqlalchemy import literal, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.interfaces.link_repository import IShortLinkRepository
from src.application.pagination import LinkCursor
from src.domain.entities.link_target import LinkTarget
from src.domain.entities.short_link import ShortLink
from src.domain.exceptions.link_exceptions import LinkAlreadyExistsError
from src.infrastructure.models.short_link import ShortLink as ShortLinkModel


def _to_entity(model: ShortLinkModel) -> ShortLink:
    return ShortLink(
        id=model.id,
        user_id=model.user_id,
        scode=model.short_code,
        original_url=model.original_url,
        click_count=model.click_count,
        created_at=model.created_at,
        expires_at=model.expires_at,
        is_active=model.is_active,
    )


class ShortLinkRepository(IShortLinkRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_link(self, link: ShortLink) -> ShortLink:
        # A conflict inserts nothing instead of failing, so the transaction stays usable
        # and the caller can retry with another code.
        model = await self._session.scalar(
            insert(ShortLinkModel)
            .values(
                user_id=link.user_id,
                short_code=link.short_code,
                original_url=link.original_url,
                click_count=link.click_count,
                expires_at=link.expires_at,
                is_active=link.is_active,
            )
            .on_conflict_do_nothing(index_elements=[ShortLinkModel.short_code])
            .returning(ShortLinkModel)
        )
        if model is None:
            raise LinkAlreadyExistsError(f"Short code '{link.short_code}' is taken")
        return _to_entity(model)

    async def get_by_code(self, code: str) -> ShortLink | None:
        result = await self._session.execute(
            select(ShortLinkModel).where(ShortLinkModel.short_code == code)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return _to_entity(model)

    async def get_target(self, code: str) -> LinkTarget | None:
        result = await self._session.execute(
            select(ShortLinkModel.id, ShortLinkModel.original_url, ShortLinkModel.expires_at).where(
                ShortLinkModel.short_code == code, ShortLinkModel.is_active
            )
        )
        row = result.one_or_none()
        return None if row is None else LinkTarget(row.id, row.original_url, row.expires_at)

    async def list_by_user(
        self, user_id: UUID, limit: int, after: LinkCursor | None = None
    ) -> list[ShortLink]:
        position = tuple_(ShortLinkModel.created_at, ShortLinkModel.id)
        query = select(ShortLinkModel).where(ShortLinkModel.user_id == user_id)
        if after is not None:
            # Goes straight to the place in the index. OFFSET would read and discard every
            # earlier link, and skip or repeat some when links are added meanwhile.
            query = query.where(
                position < tuple_(literal(after.created_at), literal(after.link_id))
            )
        newest_first = (ShortLinkModel.created_at.desc(), ShortLinkModel.id.desc())
        models = await self._session.scalars(query.order_by(*newest_first).limit(limit))
        return [_to_entity(model) for model in models]

    async def delete_link(self, code: str) -> None:
        result = await self._session.execute(
            select(ShortLinkModel).where(ShortLinkModel.short_code == code)
        )
        model = result.scalar_one_or_none()
        if model:
            await self._session.delete(model)
