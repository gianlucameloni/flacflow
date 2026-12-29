"""Refresh populates local edition evidence without rebuilding album or track IDs."""
import sqlalchemy as sa
from alembic import op

revision = "0063"
down_revision = "0062"


def upgrade() -> None:
    for name in ("family_key", "edition_tag"):
        op.add_column("libraryalbum", sa.Column(name, sa.String(), nullable=True))
    op.create_index("ix_libraryalbum_family_key", "libraryalbum", ["family_key"])
    op.add_column("librarytrack", sa.Column("bit_depth", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_index("ix_libraryalbum_family_key", table_name="libraryalbum")
    # Rebuilding the parent table would cascade to every indexed track.
    op.drop_column("libraryalbum", "family_key")
    op.drop_column("libraryalbum", "edition_tag")
    op.drop_column("librarytrack", "bit_depth")
