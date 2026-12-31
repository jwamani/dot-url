"""drop the redundant index on link_clicks

ix_link_clicks_link_time starts with link_id, so it already answers every query that
ix_link_clicks_link_id could. One index less to update for every click.

Revision ID: c7e2a9054d18
Revises: a3f1c7d92b40
Create Date: 2027-01-01 00:10:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "c7e2a9054d18"
down_revision: str | Sequence[str] | None = "a3f1c7d92b40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_link_clicks_link_id", table_name="link_clicks")


def downgrade() -> None:
    op.create_index("ix_link_clicks_link_id", "link_clicks", ["link_id"])
