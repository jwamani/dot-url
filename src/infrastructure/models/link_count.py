import uuid
from datetime import datetime

from sqlalchemy import UUID, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.database.base import Base


class LinkClick(Base):
    __tablename__ = "link_clicks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    link_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("short_links.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Part of the key because it decides the partition. A repeated click carries the same time.
    clicked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, server_default=func.now()
    )
    # Optional analytics
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)  # "US", "GB"
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)

    __table_args__ = (
        # Deleting a link has to find its clicks. Also serves the clicks of a link over time.
        Index("ix_link_clicks_link_time", "link_id", "clicked_at"),
        # One partition per month; see clicks/partitions.py
        {"postgresql_partition_by": "RANGE (clicked_at)"},
    )
