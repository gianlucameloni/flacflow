"""Per-source staging for additions to an open workspace."""
import sqlalchemy as sa
from alembic import op

revision = "0050"
down_revision = "0049"


def upgrade() -> None:
    op.add_column("workspace", sa.Column("mounts", sa.JSON, nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("workspace", "mounts")
