import logging
from collections.abc import Sequence
from time import monotonic, time_ns
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from src.application.interfaces.click_queue import IClickConsumer
from src.domain.entities.click import Click
from src.infrastructure.clicks.encoding import FIELD, STREAM, TRACE_FIELD, decode
from src.infrastructure.observability.tracing import continue_trace

logger = logging.getLogger(__name__)

GROUP = "click-writers"
BATCH_SIZE = 500
WAIT_MILLISECONDS = 1000
# Longer than any batch should take, so that clicks are only taken over from a dead worker.
ABANDONED_AFTER_SECONDS = 30.0

Entries = list[tuple[bytes, dict[bytes, bytes] | None]]


class RedisClickConsumer(IClickConsumer):
    """Reads the stream as one member of a consumer group.

    Redis remembers which clicks each worker has received but not acknowledged. When a worker
    dies, another one takes those over.
    """

    def __init__(
        self, redis: Redis, name: str, abandoned_after: float = ABANDONED_AFTER_SECONDS
    ) -> None:
        self._redis = redis
        self._name = name
        self._abandoned_after = abandoned_after
        self._next_takeover = 0.0
        self._entry_ids: list[bytes] = []
        self._clicks: list[Click] = []
        self._traces: list[str] = []
        self._read_at = 0

    async def prepare(self) -> None:
        """Create the consumer group if needed, starting from the oldest queued click."""
        try:
            await self._redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise

    async def read(self) -> Sequence[Click]:
        if not self._entry_ids:
            entries = await self._take_over() or await self._read_new()
            self._entry_ids = [entry_id for entry_id, _ in entries]
            self._clicks = _decode_all(entries)
            self._traces = [
                fields[TRACE_FIELD].decode()
                for _, fields in entries
                if fields is not None and TRACE_FIELD in fields
            ]
            self._read_at = time_ns()
            if self._entry_ids and not self._clicks:
                await self.acknowledge()
        return self._clicks

    async def acknowledge(self) -> None:
        async with self._redis.pipeline(transaction=True) as pipeline:
            pipeline.xack(STREAM, GROUP, *self._entry_ids)
            # Acknowledged entries stay in a stream until deleted, and would fill it up.
            pipeline.xdel(STREAM, *self._entry_ids)
            await pipeline.execute()
        # One write serves many visits, so it shows up in the trace of each.
        for trace in self._traces:
            continue_trace(
                "worker store click", trace, self._read_at, {"batch_size": len(self._clicks)}
            )
        self._entry_ids, self._clicks, self._traces = [], [], []

    async def queue_length(self) -> int:
        return int(await self._redis.xlen(STREAM))

    async def _take_over(self) -> Entries:
        if monotonic() < self._next_takeover:
            return []
        reply = await self._redis.xautoclaim(
            STREAM,
            GROUP,
            self._name,
            min_idle_time=int(self._abandoned_after * 1000),
            count=BATCH_SIZE,
        )
        entries: Entries = reply[1]
        # After finding some, look again at once: a dead worker may have left many batches.
        if not entries:
            self._next_takeover = monotonic() + self._abandoned_after
        return entries

    async def _read_new(self) -> Entries:
        # Any: the client's type covers several protocol versions, and ours returns lists.
        reply: Any = await self._redis.xreadgroup(
            GROUP, self._name, {STREAM: ">"}, count=BATCH_SIZE, block=WAIT_MILLISECONDS
        )
        if not reply:
            return []
        entries: Entries = reply[0][1]
        return entries


def _decode_all(entries: Entries) -> list[Click]:
    clicks = []
    for entry_id, fields in entries:
        try:
            clicks.append(decode((fields or {})[FIELD]))
        except (KeyError, TypeError, ValueError):
            # Trying again cannot help, and keeping it would block every click behind it.
            logger.exception("Discarding unreadable click %s", entry_id)
    return clicks
