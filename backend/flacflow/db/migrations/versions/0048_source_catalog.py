"""Multi-folder workspace roots and lightweight source album catalog cache."""

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace",
        sa.Column("source_roots", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.create_table(
        "sourcealbumcache",
        sa.Column("folder_rel", sa.String(), nullable=False),
        sa.Column("sig_mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("sig_size", sa.BigInteger(), nullable=False),
        sa.Column("sig_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sample_rel", sa.String(), nullable=False, server_default=""),
        sa.Column("meta", sa.JSON(), nullable=False, server_default="{}"),
        sa.PrimaryKeyConstraint("folder_rel"),
    )


def downgrade() -> None:
    op.drop_table("sourcealbumcache")
    op.drop_column("workspace", "source_roots")
