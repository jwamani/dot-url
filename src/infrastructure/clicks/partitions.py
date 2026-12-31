import logging
import re
from datetime import UTC, date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

logger = logging.getLogger(__name__)

# Clicks of a month without a partition cannot be stored, so there are always some to spare.
MONTHS_AHEAD = 3

_LIST = text(
    "SELECT child.relname, pg_get_expr(child.relpartbound, child.oid) "
    "FROM pg_inherits JOIN pg_class child ON child.oid = inhrelid "
    "WHERE inhparent = 'link_clicks'::regclass"
)
# For example: FOR VALUES FROM ('2027-01-01 00:00:00+00') TO ('2027-02-01 00:00:00+00')
_END = re.compile(r"TO \('(\d{4})-(\d\d)-(\d\d) 00:00:00\+00'\)$")


def add_months(day: date, months: int) -> date:
    """Return the first day of the month that is so many months later, or earlier."""
    total = day.year * 12 + day.month - 1 + months
    return date(total // 12, total % 12 + 1, 1)


class ClickPartitions:
    """Creates the partitions of link_clicks in time, and drops those that are too old."""

    def __init__(self, engine: AsyncEngine, keep_months: int) -> None:
        self._engine = engine
        self._keep_months = keep_months

    async def maintain(self, today: date | None = None) -> None:
        today = today or datetime.now(UTC).date()
        async with self._engine.begin() as connection:
            # Both steps lock the table for a moment. Rather fail and try again later than make
            # every other query wait behind us.
            await connection.execute(text("SET LOCAL lock_timeout = '2s'"))
            await connection.execute(text("SET LOCAL timezone = 'UTC'"))
            # One worker at a time; the lock ends with the transaction.
            await connection.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('link_clicks partitions'))")
            )
            ends = await self._ends(connection)
            await self._create(connection, max(ends.values()), add_months(today, MONTHS_AHEAD + 1))
            # A partition goes only once its last day is old enough.
            await self._drop(connection, ends, add_months(today, -self._keep_months))

    async def _ends(self, connection: AsyncConnection) -> dict[str, date]:
        ends = {}
        for name, bounds in await connection.execute(_LIST):
            match = _END.search(bounds)
            if match is None:
                raise ValueError(f"Partition {name} has unexpected bounds: {bounds}")
            ends[name] = date(*map(int, match.groups()))
        return ends

    async def _create(self, connection: AsyncConnection, start: date, until: date) -> None:
        while start < until:
            end = add_months(start, 1)
            name = f"link_clicks_{start:%Y_%m}"
            await connection.execute(
                text(
                    f"CREATE TABLE {name} PARTITION OF link_clicks "
                    f"FOR VALUES FROM ('{start} 00:00+00') TO ('{end} 00:00+00')"
                )
            )
            logger.info("Created partition %s", name)
            start = end

    async def _drop(self, connection: AsyncConnection, ends: dict[str, date], oldest: date) -> None:
        for name, end in ends.items():
            if end <= oldest:
                await connection.execute(text(f"DROP TABLE {name}"))
                logger.info("Dropped partition %s, older than %s months", name, self._keep_months)
