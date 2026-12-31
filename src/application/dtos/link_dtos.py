from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl


class CreateShortLinkRequest(BaseModel):
    original_url: HttpUrl
    user_id: UUID = Field(..., description="Owner of the shortlink")


class ShortLinkResponse(BaseModel):
    id: str
    user_id: str | None
    original_url: str
    short_code: str
    click_count: int
    expires_at: datetime | None = None
    created_at: datetime
