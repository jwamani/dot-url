from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

from src.application.dtos.link_dtos import CreateShortLinkRequest, ShortLinkResponse
from src.application.interfaces.id_gen_repository import AbstractIdGenerator
from src.application.interfaces.link_cache import ILinkCache
from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.domain.entities.link_target import LinkTarget
from src.domain.entities.short_link import ShortLink
from src.domain.exceptions.link_exceptions import LinkAlreadyExistsError

# Random codes rarely collide; repeated collisions mean the code space is filling up.
MAX_CODE_ATTEMPTS = 5


class CreateShortLink:
    def __init__(
        self, uow: AbstractUnitOfWork, id_generator: AbstractIdGenerator, cache: ILinkCache
    ) -> None:
        self._uow = uow
        self._id_generator = id_generator
        self._cache = cache

    async def execute(self, request: CreateShortLinkRequest, user_id: UUID) -> ShortLinkResponse:
        async with self._uow as uow:
            created = await self._create_with_free_code(uow, str(request.original_url), user_id)
            await uow.commit()
        if created.id is not None:
            target = LinkTarget(created.id, created.original_url, created.expires_at)
            # Replaces a cached "missing" left by someone who tried the code before it existed.
            await self._cache.put(created.short_code, target)

        return ShortLinkResponse(
            id=str(created.id) if created.id is not None else "",
            user_id=str(created.user_id) if created.user_id is not None else None,
            original_url=created.original_url,
            short_code=created.short_code,
            click_count=created.click_count,
            expires_at=created.expires_at,
            created_at=created.created_at,
        )

    async def _create_with_free_code(
        self, uow: AbstractUnitOfWork, original_url: str, user_id: UUID
    ) -> ShortLink:
        for _ in range(MAX_CODE_ATTEMPTS - 1):
            with suppress(LinkAlreadyExistsError):
                return await uow.links.create_link(self._new_link(original_url, user_id))
        return await uow.links.create_link(self._new_link(original_url, user_id))

    def _new_link(self, original_url: str, user_id: UUID) -> ShortLink:
        return ShortLink(
            user_id=user_id,
            scode=self._id_generator.generate(),
            original_url=original_url,
            click_count=0,
            created_at=datetime.now(UTC),
        )
