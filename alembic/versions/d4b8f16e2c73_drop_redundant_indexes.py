"""drop indexes that others already cover

The unique constraints on short_code, email and api_key_hash have indexes of their own.
ix_short_links_user_created starts with user_id, so it also finds the links of a user.
Nothing asks for all active users, which are nearly all of them anyway.

Revision ID: d4b8f16e2c73
Revises: c7e2a9054d18
Create Date: 2027-01-01 02:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d4b8f16e2c73"
down_revision: str | Sequence[str] | None = "c7e2a9054d18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE = sa.text("is_active = TRUE")


def upgrade() -> None:
    # CONCURRENTLY waits for running queries instead of blocking new ones. It cannot run inside
    # a transaction, so an interrupted run may have done half: if_exists lets it run again.
    with op.get_context().autocommit_block():
        for name, table in (
            ("ix_short_links_short_code", "short_links"),
            ("ix_short_links_active_code", "short_links"),
            ("ix_short_links_user_id", "short_links"),
            ("ix_users_email", "users"),
            ("ix_users_api_key_hash", "users"),
            ("ix_users_active", "users"),
        ):
            op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)


def downgrade() -> None:
    op.create_index("ix_users_active", "users", ["is_active"], postgresql_where=ACTIVE)
    op.create_index("ix_users_api_key_hash", "users", ["api_key_hash"], unique=True)
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_short_links_user_id", "short_links", ["user_id"])
    op.create_index(
        "ix_short_links_active_code", "short_links", ["short_code"], postgresql_where=ACTIVE
    )
    op.create_index("ix_short_links_short_code", "short_links", ["short_code"], unique=True)
