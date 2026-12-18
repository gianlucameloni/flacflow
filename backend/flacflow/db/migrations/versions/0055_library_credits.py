"""Rebuild display credits from indexed arrays without opening the user's audio."""
from alembic import op

revision = "0055"
down_revision = "0054"


def upgrade() -> None:
    op.execute("""
        UPDATE librarytrack SET artist = (
            SELECT group_concat(value, ' · ') FROM json_each(browse_tags, '$.ARTIST')
        ) WHERE json_array_length(browse_tags, '$.ARTIST') > 1
    """)
    # Keep identity keys intact. An album needs a consistent credit across all tracks.
    op.execute("""
        WITH credits AS (
            SELECT album_id, coalesce(
                json_extract(browse_tags, '$.ALBUMARTIST'),
                json_extract(album_tags, '$.ALBUMARTIST'),
                json_extract(browse_tags, '$.ARTIST')
            ) AS names FROM librarytrack
        ), shared AS (
            SELECT album_id, min(names) AS names FROM credits GROUP BY album_id
            HAVING count(names) = count(*) AND min(names) = max(names) AND json_array_length(min(names)) > 1
        )
        UPDATE libraryalbum AS album SET artist = (
            SELECT group_concat(value, ' · ') FROM shared, json_each(shared.names)
            WHERE shared.album_id = album.id
        ) WHERE id IN (SELECT album_id FROM shared)
    """)


def downgrade() -> None:
    # Derived display strings are also understood by previous versions.
    pass
