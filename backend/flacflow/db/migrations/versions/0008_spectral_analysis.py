"""spectral analysis cache on tracks (DESIGN 12.2)

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("track") as b:
        b.add_column(
            sa.Column("analysis_status", sa.String(), nullable=False, server_default="pending")
        )
        b.add_column(sa.Column("analysis_data", sa.JSON(), nullable=True))
        b.add_column(sa.Column("analysis_message", sa.String(), nullable=True))
        b.add_column(sa.Column("analysis_size", sa.Integer(), nullable=True))
        b.add_column(sa.Column("analysis_mtime_ns", sa.BigInteger(), nullable=True))
        b.add_column(sa.Column("analysis_checked_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("track") as b:
        for c in ("analysis_checked_at", "analysis_mtime_ns", "analysis_size",
                  "analysis_message", "analysis_data", "analysis_status"):
            b.drop_column(c)
