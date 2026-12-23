"""Plays waiting for Last.fm."""
import sqlalchemy as sa
from alembic import op

revision = "0057"
down_revision = "0056"


def upgrade() -> None:
    op.create_table(
        "lastfmplay",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("played_at", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("artist", sa.String(), nullable=False),
        sa.Column("album", sa.String(), nullable=False),
        sa.Column("album_artist", sa.String(), nullable=False),
        sa.Column("duration", sa.Float(), nullable=False),
        sa.Column("track", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
    )
    op.create_index("ix_lastfmplay_played_at", "lastfmplay", ["played_at"])


def downgrade() -> None:
    op.drop_table("lastfmplay")
