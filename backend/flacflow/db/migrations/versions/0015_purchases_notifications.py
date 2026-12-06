"""new-purchases poller state and notification targets (DESIGN 13.6)

Revision ID: 0015
Revises: 0014
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "seenpurchase",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False, server_default="folder"),
        sa.Column("status", sa.String(), nullable=False, server_default="new"),
        sa.Column("first_seen", sa.DateTime(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("flac_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("albums", sa.JSON(), nullable=False),
    )
    op.create_index("ix_seenpurchase_path", "seenpurchase", ["path"], unique=True)
    op.create_table(
        "notificationtarget",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False, server_default="ntfy"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("events", sa.JSON(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_at", sa.DateTime(), nullable=True),
        sa.Column("last_ok", sa.Boolean(), nullable=True),
        sa.Column("last_message", sa.String(), nullable=True),
    )
    op.create_index("ix_notificationtarget_name", "notificationtarget", ["name"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_notificationtarget_name", table_name="notificationtarget")
    op.drop_table("notificationtarget")
    op.drop_index("ix_seenpurchase_path", table_name="seenpurchase")
    op.drop_table("seenpurchase")
