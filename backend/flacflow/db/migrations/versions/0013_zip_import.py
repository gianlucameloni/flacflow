"""ZIP import: workspace source kind, staging dir and ZIP identity (DESIGN 13.2)

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspace") as b:
        b.add_column(sa.Column("source_kind", sa.String(), nullable=False, server_default="folder"))
        b.add_column(sa.Column("staging_dir", sa.String(), nullable=True))
        b.add_column(sa.Column("zip_size", sa.Integer(), nullable=True))
        b.add_column(sa.Column("zip_mtime_ns", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("workspace") as b:
        b.drop_column("zip_mtime_ns")
        b.drop_column("zip_size")
        b.drop_column("staging_dir")
        b.drop_column("source_kind")
