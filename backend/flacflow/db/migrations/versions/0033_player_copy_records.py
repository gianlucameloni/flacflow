"""Record verified transfers for player updates."""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "playercopyrecord",
        sa.Column("device_id", sa.String(), nullable=False),
        sa.Column("source_root", sa.String(), nullable=False),
        sa.Column("rel_path", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("source_stat", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("device_id", "source_root", "rel_path"),
    )


def downgrade() -> None:
    op.drop_table("playercopyrecord")
