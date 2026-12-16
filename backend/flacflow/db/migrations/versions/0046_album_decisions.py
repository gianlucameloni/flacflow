"""Album-level decisions share the workspace's linear history."""
import sqlalchemy as sa
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("changeset", sa.Column("review", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("changeset", "review")
