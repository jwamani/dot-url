"""Tests for recording clicks."""

from uuid import uuid4

from src.application.click_recorder import ClickRecorder, Visitor
from src.domain.exceptions.limit_exceptions import ServiceUnavailableError
from tests.unit.fakes import FakeClickQueue, FakeClickRepository, FakeUnitOfWork


async def test_queued_click_is_not_written_directly() -> None:
    clicks, queue = FakeClickRepository(), FakeClickQueue()
    uow = FakeUnitOfWork(clicks=clicks)

    await ClickRecorder(queue, lambda: uow, None).record(uuid4(), Visitor())

    assert len(queue.queued) == 1
    assert clicks.recorded == []


async def test_click_refused_by_the_queue_is_written_directly() -> None:
    clicks, link_id = FakeClickRepository(), uuid4()
    uow = FakeUnitOfWork(clicks=clicks)

    await ClickRecorder(FakeClickQueue(accepts=False), lambda: uow, None).record(link_id, Visitor())

    assert [click.link_id for click in clicks.recorded] == [link_id]


async def test_address_is_only_kept_as_a_keyed_hash() -> None:
    async def recorded_hash(key: str | None) -> str | None:
        queue = FakeClickQueue()
        await ClickRecorder(queue, FakeUnitOfWork, key).record(uuid4(), Visitor(ip="192.0.2.1"))
        return queue.queued[0].ip_hash

    with_key = await recorded_hash("secret")
    assert with_key is not None
    assert len(with_key) == 64
    assert with_key == await recorded_hash("secret")
    assert with_key != await recorded_hash("another secret")
    assert await recorded_hash(None) is None


async def test_user_agent_always_fits_the_database() -> None:
    queue = FakeClickQueue()

    await ClickRecorder(queue, FakeUnitOfWork, None).record(
        uuid4(), Visitor(user_agent="a\0b" + "c" * 500)
    )

    user_agent = queue.queued[0].user_agent
    assert user_agent is not None
    assert user_agent.startswith("abc")
    assert len(user_agent) == 255


async def test_visitor_is_not_refused_when_a_click_cannot_be_kept() -> None:
    def unavailable() -> FakeUnitOfWork:
        raise ServiceUnavailableError

    await ClickRecorder(FakeClickQueue(accepts=False), unavailable, None).record(uuid4(), Visitor())
