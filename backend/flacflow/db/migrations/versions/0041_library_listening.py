"""Store opt-in shared Library listening history."""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "librarylisteningoptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("retention_days", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.BigInteger()),
        sa.Column("accept_since", sa.BigInteger(), nullable=False),
        sa.Column("excluded_devices", sa.JSON(), nullable=False),
    )
    op.create_table(
        "librarylisten",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("played_at", sa.BigInteger(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("artist", sa.String(), nullable=False),
        sa.Column("album", sa.String(), nullable=False),
        sa.Column("album_artist", sa.String(), nullable=False),
        sa.Column("duration", sa.Float(), nullable=False),
        sa.Column("disc", sa.Integer()),
        sa.Column("track", sa.Integer()),
        sa.Column("seconds", sa.Float()),
        sa.Column("coverage", sa.Float()),
    )
    op.create_index("ix_librarylisten_played_at", "librarylisten", ["played_at"])


def downgrade() -> None:
    op.drop_table("librarylisten")
    op.drop_table("librarylisteningoptions")
