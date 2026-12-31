"""split link_clicks by month

Old months can then be dropped at once, instead of deleting their rows one by one.

The existing table is not copied: it becomes the first partition. The slow steps run while
clicks are still being written, and only the final switch needs the table for itself.

Revision ID: e91d5a3c7f20
Revises: d4b8f16e2c73
Create Date: 2027-01-01 02:30:00

"""

from collections.abc import Sequence
from datetime import UTC, date, datetime

from alembic import op

revision: str = "e91d5a3c7f20"
down_revision: str | Sequence[str] | None = "d4b8f16e2c73"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _month(offset: int) -> date:
    today = datetime.now(UTC).date()
    months = today.year * 12 + today.month - 1 + offset
    return date(months // 12, months % 12 + 1, 1)


def upgrade() -> None:
    # The existing table takes everything before this: this month, because clicks keep arriving
    # while this runs, and the next one, in case the month ends meanwhile.
    end = _month(2)

    with op.get_context().autocommit_block():
        # Left over if an earlier run was interrupted; it may be incomplete.
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS link_clicks_history_pkey")
        # A partitioned table can only guarantee uniqueness per partition, so its key must
        # include the column that decides the partition.
        op.execute(
            "CREATE UNIQUE INDEX CONCURRENTLY link_clicks_history_pkey "
            "ON link_clicks (id, clicked_at)"
        )
        op.execute("ALTER TABLE link_clicks DROP CONSTRAINT IF EXISTS before_partitions")
        # Proves that every row belongs in the first partition, so that attaching it does not
        # have to read the whole table while everyone waits. NOT VALID adds the rule for new
        # rows at once, and VALIDATE checks the old ones without blocking writes.
        op.execute(
            "ALTER TABLE link_clicks ADD CONSTRAINT before_partitions "
            f"CHECK (clicked_at < '{end} 00:00+00') NOT VALID"
        )
        op.execute("ALTER TABLE link_clicks VALIDATE CONSTRAINT before_partitions")

    # Give up quickly instead of waiting for a long query, with every new query waiting behind us.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE link_clicks RENAME TO link_clicks_history")
    op.execute("DROP INDEX ix_link_clicks_clicked_at")
    op.execute("ALTER INDEX ix_link_clicks_link_time RENAME TO link_clicks_history_link_time")
    op.execute("ALTER TABLE link_clicks_history DROP CONSTRAINT link_clicks_pkey")
    op.execute(
        "ALTER TABLE link_clicks_history ADD CONSTRAINT link_clicks_history_pkey "
        "PRIMARY KEY USING INDEX link_clicks_history_pkey"
    )
    op.execute(
        """
        CREATE TABLE link_clicks (
            id uuid NOT NULL,
            link_id uuid NOT NULL,
            clicked_at timestamptz NOT NULL DEFAULT now(),
            ip_hash varchar(64),
            country varchar(2),
            user_agent varchar(255),
            CONSTRAINT link_clicks_pkey PRIMARY KEY (id, clicked_at),
            CONSTRAINT link_clicks_link_id_fkey FOREIGN KEY (link_id)
                REFERENCES short_links (id) ON DELETE CASCADE
        ) PARTITION BY RANGE (clicked_at)
        """
    )
    op.execute("CREATE INDEX ix_link_clicks_link_time ON link_clicks (link_id, clicked_at)")
    op.execute(
        "ALTER TABLE link_clicks ATTACH PARTITION link_clicks_history "
        f"FOR VALUES FROM (MINVALUE) TO ('{end} 00:00+00')"
    )
    op.execute("ALTER TABLE link_clicks_history DROP CONSTRAINT before_partitions")
    # The worker adds the later ones.
    op.execute(
        f"CREATE TABLE link_clicks_{end:%Y_%m} PARTITION OF link_clicks "
        f"FOR VALUES FROM ('{end} 00:00+00') TO ('{_month(3)} 00:00+00')"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE link_clicks RENAME TO link_clicks_partitioned")
    op.execute("ALTER INDEX link_clicks_pkey RENAME TO link_clicks_partitioned_pkey")
    op.execute("ALTER INDEX ix_link_clicks_link_time RENAME TO link_clicks_partitioned_link_time")
    op.execute(
        """
        CREATE TABLE link_clicks (
            id uuid NOT NULL CONSTRAINT link_clicks_pkey PRIMARY KEY,
            link_id uuid NOT NULL CONSTRAINT link_clicks_link_id_fkey
                REFERENCES short_links (id) ON DELETE CASCADE,
            clicked_at timestamptz NOT NULL DEFAULT now(),
            ip_hash varchar(64),
            country varchar(2),
            user_agent varchar(255)
        )
        """
    )
    op.execute(
        "INSERT INTO link_clicks (id, link_id, clicked_at, ip_hash, country, user_agent) "
        "SELECT id, link_id, clicked_at, ip_hash, country, user_agent FROM link_clicks_partitioned"
    )
    op.execute("DROP TABLE link_clicks_partitioned")
    op.execute("CREATE INDEX ix_link_clicks_clicked_at ON link_clicks (clicked_at)")
    op.execute("CREATE INDEX ix_link_clicks_link_time ON link_clicks (link_id, clicked_at)")
