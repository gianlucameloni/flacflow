"""Persist the read-only local music library index."""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "libraryfolder",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("path", sa.String(), unique=True, nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("scanned_at", sa.String()),
        sa.Column("identity", sa.String()),
        sa.Column("album_count", sa.Integer(), nullable=False),
        sa.Column("track_count", sa.Integer(), nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "libraryalbum",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("folder_id", sa.Integer(), sa.ForeignKey("libraryfolder.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("folder", sa.String(), nullable=False),
        sa.Column("artist", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("artist_key", sa.String(), nullable=False),
        sa.Column("title_key", sa.String(), nullable=False),
        sa.Column("metadata_key", sa.String()),
        sa.Column("release_id", sa.String()),
        sa.Column("release_group_id", sa.String()),
        sa.Column("edition", sa.String()),
        sa.Column("provider", sa.String()),
        sa.Column("source", sa.String()),
        sa.Column("search_text", sa.String(), nullable=False),
        sa.Column("track_count", sa.Integer(), nullable=False),
        sa.Column("formats", sa.JSON(), nullable=False),
        sa.Column("sample_path", sa.String(), nullable=False),
        sa.Column("sample_signature", sa.String(), nullable=False),
        sa.Column("cover_path", sa.String()),
        sa.Column("cover_audio", sa.String()),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_libraryalbum_folder_key", "libraryalbum", ["folder_id", "key"], unique=True)
    op.create_index("ix_libraryalbum_order", "libraryalbum", ["artist_key", "title_key", "id"])
    for key in ("metadata_key", "release_id", "release_group_id"):
        op.create_index(f"ix_libraryalbum_{key}", "libraryalbum", [key])
    op.create_table(
        "librarytrack",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("libraryalbum.id", ondelete="CASCADE"), nullable=False),
        sa.Column("path", sa.String(), unique=True, nullable=False),
        sa.Column("signature", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("artist", sa.String(), nullable=False),
        sa.Column("disc", sa.Integer()),
        sa.Column("track", sa.Integer()),
        sa.Column("format", sa.String(), nullable=False),
        sa.Column("duration", sa.Float(), nullable=False),
        sa.Column("sample_rate", sa.Integer()),
        sa.Column("channels", sa.Integer()),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("audio_key", sa.String()),
        sa.Column("embedded_cover", sa.Boolean(), nullable=False),
        sa.Column("album_tags", sa.JSON(), nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_librarytrack_album_id", "librarytrack", ["album_id"])
    op.create_index("ix_librarytrack_audio_key", "librarytrack", ["audio_key"])


def downgrade() -> None:
    for table in ("librarytrack", "libraryalbum", "libraryfolder"):
        op.drop_table(table)
