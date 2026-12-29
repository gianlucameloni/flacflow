"""Populate optional publication identifiers on the next header refresh."""
import sqlalchemy as sa
from alembic import op

revision = "0065"
down_revision = "0064"

_FIELDS = ("barcode_key", "discogs_id")


def upgrade() -> None:
    for name in _FIELDS:
        op.add_column("libraryalbum", sa.Column(name, sa.String(), nullable=True))
        op.create_index("ix_libraryalbum_" + name, "libraryalbum", [name])


def downgrade() -> None:
    for name in _FIELDS:
        op.drop_index("ix_libraryalbum_" + name, table_name="libraryalbum")
        op.drop_column("libraryalbum", name)
