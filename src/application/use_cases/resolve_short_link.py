from src.application.click_recorder import ClickRecorder, Visitor
from src.application.link_lookup import LinkLookup
from src.domain.entities.link_target import LinkTarget
from src.domain.exceptions.link_exceptions import LinkExpiredError, LinkNotFoundError


class ResolveShortLink:
    def __init__(self, lookup: LinkLookup, recorder: ClickRecorder) -> None:
        self._lookup = lookup
        self._recorder = recorder

    async def execute(self, code: str, visitor: Visitor) -> LinkTarget:
        target = await self._lookup.find(code)
        if target is None:
            raise LinkNotFoundError(f"Link '{code}' not found")
        # Checked on every request, so a cached link stops working the moment it expires.
        if target.is_expired():
            raise LinkExpiredError(f"Link '{code}' has expired")
        await self._recorder.record(target.link_id, visitor)
        return target
