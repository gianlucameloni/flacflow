"""Add normalized track search and faceted library browsing."""

import sqlalchemy as sa
from alembic import op

from flacflow.core.library_metadata import browse_values

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("librarytrack", sa.Column("browse_tags", sa.JSON()))
    op.add_column("librarytrack", sa.Column("search_text", sa.String(), server_default="", nullable=False))
    values = op.create_table(
        "librarytrackvalue",
        sa.Column("track_id", sa.Integer(), sa.ForeignKey("librarytrack.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("field", sa.String(), primary_key=True),
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("value", sa.String(), nullable=False),
    )
    op.create_index("ix_librarytrackvalue_lookup", "librarytrackvalue", ["field", "key", "track_id"])
    db = op.get_bind()
    query = sa.text("""
        SELECT t.id, t.title, t.artist, t.path, t.format, t.sample_rate, t.album_tags, t.browse_tags,
               a.provider, a.source, a.cover_path, a.cover_audio, f.kind
        FROM librarytrack AS t
        JOIN libraryalbum AS a ON a.id = t.album_id
        JOIN libraryfolder AS f ON f.id = a.folder_id
        WHERE t.id > :last ORDER BY t.id LIMIT 500
    """).columns(album_tags=sa.JSON())
    last = 0
    while rows := db.execute(query, {"last": last}).mappings().all():
        search_rows = []
        facet_rows = []
        for row in rows:
            text, facets = browse_values(row, row, row["kind"])
            search_rows.append({"id": row["id"], "search": text})
            facet_rows.extend({"track_id": row["id"], **facet} for facet in facets)
        db.execute(sa.text("UPDATE librarytrack SET search_text = :search WHERE id = :id"), search_rows)
        if facet_rows:
            db.execute(values.insert(), facet_rows)
        last = rows[-1]["id"]


def downgrade() -> None:
    op.drop_table("librarytrackvalue")
    op.drop_column("librarytrack", "search_text")
    op.drop_column("librarytrack", "browse_tags")
