from collections import Counter
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.interfaces.click_repository import IClickRepository
from src.domain.entities.click import Click

# Locked in a fixed order: two batches that lock the same links in different orders would
# wait for each other forever.
_LOCK_LINKS = text(
    "SELECT id FROM short_links WHERE id = ANY(CAST(:ids AS uuid[])) ORDER BY id FOR NO KEY UPDATE"
)
# One array per column keeps the statement the same for every batch size.
_INSERT_CLICKS = text(
    "INSERT INTO link_clicks (id, link_id, clicked_at, ip_hash, user_agent) "
    "SELECT * FROM unnest(CAST(:ids AS uuid[]), CAST(:links AS uuid[]), "
    "CAST(:times AS timestamptz[]), CAST(:ips AS text[]), CAST(:agents AS text[])) "
    "ON CONFLICT (id, clicked_at) DO NOTHING RETURNING link_id"
)
_ADD_TO_TOTALS = text(
    "UPDATE short_links SET click_count = click_count + added.clicks "
    "FROM unnest(CAST(:ids AS uuid[]), CAST(:counts AS int[])) AS added (link_id, clicks) "
    "WHERE short_links.id = added.link_id"
)


class ClickRepository(IClickRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, clicks: Sequence[Click]) -> int:
        link_ids = list({click.link_id for click in clicks})
        existing = set(await self._session.scalars(_LOCK_LINKS, {"ids": link_ids}))
        known = [click for click in clicks if click.link_id in existing]
        if not known:
            return 0
        inserted = await self._session.scalars(
            _INSERT_CLICKS,
            {
                "ids": [click.id for click in known],
                "links": [click.link_id for click in known],
                "times": [click.clicked_at for click in known],
                "ips": [click.ip_hash for click in known],
                "agents": [click.user_agent for click in known],
            },
        )
        # Counting what was really inserted is what keeps repeated clicks out of the totals.
        added = Counter(inserted)
        if added:
            await self._session.execute(
                _ADD_TO_TOTALS, {"ids": list(added.keys()), "counts": list(added.values())}
            )
        return added.total()
