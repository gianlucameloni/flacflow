"""Mark old headers for re-reading on the next Library refresh."""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("librarytrack", sa.Column("header_revision", sa.Integer(), server_default="0", nullable=False))
    op.add_column("librarytrack", sa.Column("bitrate", sa.Integer(), nullable=True))
    op.add_column("librarytrack", sa.Column("bitrate_mode", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("librarytrack", "header_revision")
    op.drop_column("librarytrack", "bitrate_mode")
    op.drop_column("librarytrack", "bitrate")
