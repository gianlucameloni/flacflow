"""Existing albums have no reliable first scan date."""
import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0055"


def upgrade() -> None:
    op.add_column("libraryalbum", sa.Column("first_indexed_at", sa.BigInteger(), nullable=True))
    op.create_index("ix_libraryalbum_first_indexed_at", "libraryalbum", ["first_indexed_at"])


def downgrade() -> None:
    op.drop_index("ix_libraryalbum_first_indexed_at", table_name="libraryalbum")
    op.drop_column("libraryalbum", "first_indexed_at")
