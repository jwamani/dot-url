"""Integration tests for the ShortLink repository against the test database."""

from src.domain.entities.short_link import ShortLink
from src.infrastructure.repositories.link_repository import ShortLinkRepository


def _link(**overrides) -> ShortLink:
    fields = {
        "user_id": None,
        "scode": "abc123",
        "original_url": "https://example.com",
        "click_count": 0,
        "created_at": None,
    }
    fields.update(overrides)
    return ShortLink(**fields)


async def test_create_link(db_session):
    repo = ShortLinkRepository(db_session)
    created = await repo.create_link(_link())
    await db_session.commit()

    assert created.id is not None
    assert created.short_code == "abc123"
    assert created.click_count == 0


async def test_get_by_code(db_session):
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link())
    await db_session.commit()

    found = await repo.get_by_code("abc123")
    assert found is not None
    assert found.short_code == "abc123"


async def test_get_by_code_not_found(db_session):
    found = await ShortLinkRepository(db_session).get_by_code("missing")
    assert found is None


async def test_get_by_user(db_session, user_factory):
    user = await user_factory()
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link(scode="abc123", user_id=user.id))
    await db_session.commit()

    links = await repo.get_by_user(user.id)
    assert len(links) == 1
    assert links[0].short_code == "abc123"


async def test_delete_link(db_session):
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link())
    await db_session.commit()

    await repo.delete_link("abc123")
    await db_session.commit()

    assert await repo.get_by_code("abc123") is None


async def test_increment_clicks(db_session):
    repo = ShortLinkRepository(db_session)
    await repo.create_link(_link())
    await db_session.commit()

    await repo.increment_clicks("abc123")
    await db_session.commit()

    found = await repo.get_by_code("abc123")
    assert found is not None
    assert found.click_count == 1