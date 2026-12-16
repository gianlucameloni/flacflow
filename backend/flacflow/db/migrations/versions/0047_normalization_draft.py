"""One resumable, uncommitted normalization draft per workspace album."""
import sqlalchemy as sa
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("album", sa.Column("normalization_draft", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("album", "normalization_draft")
