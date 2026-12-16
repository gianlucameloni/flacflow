"""Keep optional export notes with their workspace album."""
import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("album", sa.Column("liner_notes", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("album", "liner_notes")
