"""Integration tests for the ShortLink repository against the test database."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.application.pagination import LinkCursor
from src.domain.entities.short_link import ShortLink
from src.infrastructure.repositories.link_repository import ShortLinkRepository
from tests.integration.conftest import UserFactory


def _link(user_id: UUID | None = None, code: str = "abc123") -> ShortLink:
    return ShortLink(
        user_id=user_id,
        scode=code,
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


async def test_pages_contain_every_link_once_even_if_created_together(
    db_session: AsyncSession, user_factory: UserFactory
) -> None:
    user, other = await user_factory(), await user_factory()
    assert user.id is not None
    repo = ShortLinkRepository(db_session)
    # In one transaction, so all of them get exactly the same time.
    for n in range(5):
        await repo.create_link(_link(user_id=user.id, code=f"mine{n}"))
    await repo.create_link(_link(user_id=other.id, code="theirs"))
    await db_session.commit()

    codes: list[str] = []
    after = None
    while page := await repo.list_by_user(user.id, limit=2, after=after):
        codes += [link.short_code for link in page]
        assert page[-1].id is not None
        after = LinkCursor(page[-1].created_at, page[-1].id)

    assert sorted(codes) == [f"mine{n}" for n in range(5)]


async def test_delete_link(db_session: AsyncSession) -> None:
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link())
    await db_session.commit()

    await repo.delete_link("abc123")
    await db_session.commit()

    assert await repo.get_by_code("abc123") is None
