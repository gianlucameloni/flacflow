"""Persist the international tag recovery decision with the workspace."""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workspace", sa.Column("intl_import_status", sa.String(), server_default="done", nullable=False))
    op.execute("""
        UPDATE workspace SET intl_import_status = 'pending'
        WHERE status = 'loaded' AND NOT automatic AND EXISTS (
            SELECT 1 FROM track, json_each(track.original_tags) AS tag
            WHERE track.workspace_id = workspace.id
              AND upper(tag.key) IN ('ARTIST_ORIGINAL', 'ALBUMARTIST_ORIGINAL', 'ALBUM_ORIGINAL', 'TITLE_ORIGINAL')
        )
    """)


def downgrade() -> None:
    op.drop_column("workspace", "intl_import_status")
