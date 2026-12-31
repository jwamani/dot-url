"""Integration tests for the ShortLink repository against the test database."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.entities.short_link import ShortLink
from src.infrastructure.repositories.link_repository import ShortLinkRepository
from tests.integration.conftest import UserFactory


def _link(user_id: UUID | None = None) -> ShortLink:
    return ShortLink(
        user_id=user_id,
        scode="abc123",
        original_url="https://example.com",
        click_count=0,
        created_at=None,
    )


async def test_create_link(db_session: AsyncSession) -> None:
    repo = ShortLinkRepository(db_session)
    created = await repo.create_link(_link())
    await db_session.commit()

    assert created.id is not None
    assert created.short_code == "abc123"
    assert created.click_count == 0


async def test_get_by_code(db_session: AsyncSession) -> None:
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link())
    await db_session.commit()

    found = await repo.get_by_code("abc123")
    assert found is not None
    assert found.short_code == "abc123"


async def test_get_by_code_not_found(db_session: AsyncSession) -> None:
    found = await ShortLinkRepository(db_session).get_by_code("missing")
    assert found is None


async def test_get_by_user(db_session: AsyncSession, user_factory: UserFactory) -> None:
    user = await user_factory()
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link(user_id=user.id))
    await db_session.commit()

    assert user.id is not None
    links = await repo.get_by_user(user.id)
    assert len(links) == 1
    assert links[0].short_code == "abc123"


async def test_delete_link(db_session: AsyncSession) -> None:
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link())
    await db_session.commit()

    await repo.delete_link("abc123")
    await db_session.commit()

    assert await repo.get_by_code("abc123") is None


async def test_increment_clicks(db_session: AsyncSession) -> None:
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link())
    await db_session.commit()

    await repo.increment_clicks("abc123")
    await db_session.commit()

    found = await repo.get_by_code("abc123")
    assert found is not None
    assert found.click_count == 1
