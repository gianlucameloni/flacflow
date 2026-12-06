"""integrity check cache on tracks; forced / verify flags on export items; profile ``verify``

Existing profiles get ``verify: true`` in both destinations. Existing export items keep
``verify_enabled = 0`` (they were never verified, so a ``written`` item still counts for cleanup).

Revision ID: 0007
Revises: 0006
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

profile = sa.table(
    "exportprofile",
    sa.column("id", sa.Integer),
    sa.column("flac", sa.JSON),
    sa.column("mp3", sa.JSON),
)


def _load(v):
    return json.loads(v) if isinstance(v, str) else v


def upgrade() -> None:
    with op.batch_alter_table("track") as b:
        b.add_column(
            sa.Column("integrity_status", sa.String(), nullable=False, server_default="pending")
        )
        b.add_column(sa.Column("integrity_message", sa.String(), nullable=True))
        b.add_column(sa.Column("integrity_size", sa.Integer(), nullable=True))
        b.add_column(sa.Column("integrity_mtime_ns", sa.BigInteger(), nullable=True))
        b.add_column(sa.Column("integrity_checked_at", sa.DateTime(), nullable=True))
    with op.batch_alter_table("exportitem") as b:
        b.add_column(sa.Column("forced", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(
            sa.Column("verify_enabled", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    conn = op.get_bind()
    for row in conn.execute(sa.select(profile.c.id, profile.c.flac, profile.c.mp3)).all():
        flac, mp3 = _load(row.flac), _load(row.mp3)
        if isinstance(flac, dict):
            flac = {**flac, "verify": True}
        if isinstance(mp3, dict):
            mp3 = {**mp3, "verify": True}
        conn.execute(sa.update(profile).where(profile.c.id == row.id).values(flac=flac, mp3=mp3))


def downgrade() -> None:
    with op.batch_alter_table("exportitem") as b:
        b.drop_column("verify_enabled")
        b.drop_column("forced")
    with op.batch_alter_table("track") as b:
        for c in ("integrity_checked_at", "integrity_mtime_ns", "integrity_size",
                  "integrity_message", "integrity_status"):
            b.drop_column(c)
