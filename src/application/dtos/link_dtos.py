from datetime import datetime

from pydantic import BaseModel, HttpUrl

from src.domain.entities.short_link import ShortLink


class CreateShortLinkRequest(BaseModel):
    original_url: HttpUrl


class ShortLinkResponse(BaseModel):
    id: str
    user_id: str | None
    original_url: str
    short_code: str
    click_count: int
    expires_at: datetime | None = None
    created_at: datetime

    @classmethod
    def from_entity(cls, link: ShortLink) -> "ShortLinkResponse":
        return cls(
            id=str(link.id) if link.id is not None else "",
            user_id=str(link.user_id) if link.user_id is not None else None,
            original_url=link.original_url,
            short_code=link.short_code,
            click_count=link.click_count,
            expires_at=link.expires_at,
            created_at=link.created_at,
        )


class LinkPage(BaseModel):
    links: list[ShortLinkResponse]
    # Send it back to get the next page. Missing on the last one.
    next_cursor: str | None
