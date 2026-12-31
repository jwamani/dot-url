from datetime import datetime

from pydantic import BaseModel, HttpUrl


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
