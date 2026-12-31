"""hash stored credentials

Passwords and API keys were stored as plaintext. Hash them in place, so existing keys
keep working, and rename the password column after what it now holds.

Revision ID: a3f1c7d92b40
Revises: 5648c308123e
Create Date: 2026-12-31 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from argon2 import PasswordHasher

from alembic import op

revision: str = "a3f1c7d92b40"
down_revision: str | Sequence[str] | None = "5648c308123e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    hasher = PasswordHasher()
    users = connection.execute(sa.text("SELECT id, password FROM users")).all()
    for user_id, password in users:
        connection.execute(
            sa.text("UPDATE users SET password = :hash WHERE id = :id"),
            {"hash": hasher.hash(password), "id": user_id},
        )
    # Every plaintext key starts with sk_, which a hexadecimal hash never does.
    connection.execute(
        sa.text(
            "UPDATE users SET api_key_hash = "
            "encode(sha256(convert_to(api_key_hash, 'UTF8')), 'hex') "
            "WHERE starts_with(api_key_hash, 'sk_')"
        )
    )
    op.alter_column("users", "password", new_column_name="password_hash")


def downgrade() -> None:
    # Only the name can be restored: hashing cannot be undone.
    op.alter_column("users", "password_hash", new_column_name="password")
