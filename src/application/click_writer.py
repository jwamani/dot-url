from collections.abc import Callable

from src.application.interfaces.click_queue import IClickConsumer
from src.application.interfaces.unit_of_work import AbstractUnitOfWork


class ClickWriter:
    """Moves clicks from the queue to the database, one batch at a time."""

    def __init__(
        self, consumer: IClickConsumer, uow_factory: Callable[[], AbstractUnitOfWork]
    ) -> None:
        self._consumer = consumer
        self._uow_factory = uow_factory

    async def write_batch(self) -> int:
        """Return the size of the batch, which is 0 if nothing was waiting."""
        clicks = await self._consumer.read()
        if not clicks:
            return 0
        async with self._uow_factory() as uow:
            await uow.clicks.record(clicks)
            await uow.commit()
        # Only after the commit. Crashing in between repeats the batch, which is harmless;
        # the other order would lose it.
        await self._consumer.acknowledge()
        return len(clicks)
