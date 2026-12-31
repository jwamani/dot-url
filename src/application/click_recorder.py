import hashlib
import hmac
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from src.application.interfaces.click_queue import IClickQueue
from src.application.interfaces.unit_of_work import AbstractUnitOfWork
from src.domain.entities.click import Click
from src.domain.exceptions.limit_exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)

MAX_USER_AGENT_LENGTH = 255


@dataclass(frozen=True, slots=True)
class Visitor:
    ip: str | None = None
    user_agent: str | None = None


class ClickRecorder:
    """Records clicks through the queue, or directly in the database if the queue refuses."""

    def __init__(
        self,
        queue: IClickQueue,
        uow_factory: Callable[[], AbstractUnitOfWork],
        ip_hash_key: str | None,
    ) -> None:
        self._queue = queue
        self._uow_factory = uow_factory
        self._ip_hash_key = ip_hash_key

    async def record(self, link_id: UUID, visitor: Visitor) -> None:
        click = Click(
            id=uuid4(),
            link_id=link_id,
            clicked_at=datetime.now(UTC),
            ip_hash=self._hash_ip(visitor.ip),
            user_agent=_clean(visitor.user_agent),
        )
        if await self._queue.add(click):
            return
        # The queue may have taken the click and failed to say so. Storing it here as well is
        # safe, because the database keeps only one click per id.
        try:
            async with self._uow_factory() as uow:
                await uow.clicks.record([click])
                await uow.commit()
        except ServiceUnavailableError:
            # Nowhere left to keep it. The visitor matters more than our statistics.
            logger.warning("Lost a click on link %s: queue and database unavailable", link_id)

    def _hash_ip(self, ip: str | None) -> str | None:
        # There are few enough IP addresses to try them all, so an unkeyed hash could be
        # reversed. Without a key, nothing about the address is kept.
        if ip is None or self._ip_hash_key is None:
            return None
        return hmac.new(self._ip_hash_key.encode(), ip.encode(), hashlib.sha256).hexdigest()


def _clean(user_agent: str | None) -> str | None:
    # Postgres text cannot hold NUL, and one bad click would block its whole batch.
    return user_agent.replace("\0", "")[:MAX_USER_AGENT_LENGTH] if user_agent else None
