"""Remember the physical ZIP from which the workspace was extracted."""
import sqlalchemy as sa
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workspace", sa.Column("zip_sha256", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("workspace", "zip_sha256")
