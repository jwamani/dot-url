from pydantic import BaseModel, Field, HttpUrl
from datetime import datetime
from uuid import UUID


class CreateShortLinkRequest(BaseModel):
    original_url: HttpUrl
    user_id: UUID = Field(..., description="Owner of the shortlink")


class ShortLinkResponse(BaseModel):
    id: str
    user_id: str | None
    original_url: str
    click_count: int
    expires_at: datetime | None = None
    created_at: datetime