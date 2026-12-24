"""Seed a listener on both new and existing installations."""

import time

import sqlalchemy as sa
from alembic import op

revision = "0058"
down_revision = "0057"


def upgrade() -> None:
    table = op.create_table(
        "listeningprofile",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("name_key", sa.String(), nullable=False, unique=True),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("one_default_listener", "listeningprofile", ["is_default"],
                    unique=True, sqlite_where=sa.text("is_default = 1"))
    now = time.time_ns() // 1_000_000
    op.bulk_insert(table, [dict(id=1, name="Default", name_key="default",
                                is_default=True, created_at=now, updated_at=now)])


def downgrade() -> None:
    op.drop_table("listeningprofile")
