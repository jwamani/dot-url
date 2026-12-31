from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.interfaces.link_repository import IShortLinkRepository
from src.domain.entities.short_link import ShortLink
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
    )


class ShortLinkRepository(IShortLinkRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_link(self, link: ShortLink) -> ShortLink:
        model = ShortLinkModel(
            user_id=link.user_id,
            short_code=link.short_code,
            original_url=link.original_url,
            click_count=link.click_count,
            expires_at=link.expires_at,
        )
        self._session.add(model)
        await self._session.flush()
        return _to_entity(model)

    async def get_by_code(self, code: str) -> ShortLink | None:
        result = await self._session.execute(
            select(ShortLinkModel).where(ShortLinkModel.short_code == code)
        )
        model = result.scalar_one_or_none()
        if model is None:
            return None
        return _to_entity(model)

    async def get_by_user(self, user_id: UUID) -> list[ShortLink]:
        result = await self._session.execute(
            select(ShortLinkModel).where(ShortLinkModel.user_id == user_id)
        )
        models = result.scalars().all()
        return [_to_entity(m) for m in models]

    async def delete_link(self, code: str) -> None:
        result = await self._session.execute(
            select(ShortLinkModel).where(ShortLinkModel.short_code == code)
        )
        model = result.scalar_one_or_none()
        if model:
            await self._session.delete(model)

    async def increment_clicks(self, code: str) -> None:
        # Postgres does the addition while holding the row lock. Reading the count here
        # and writing it back would lose clicks that arrive at the same time.
        await self._session.execute(
            update(ShortLinkModel)
            .where(ShortLinkModel.short_code == code)
            .values(click_count=ShortLinkModel.click_count + 1)
            .execution_options(synchronize_session=False)
        )
