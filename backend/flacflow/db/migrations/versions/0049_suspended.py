"""Existing active workspaces remain in place."""
import sqlalchemy as sa
from alembic import op

revision = "0049"
down_revision = "0048"


def upgrade() -> None:
    op.create_table("suspended",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("info", sa.JSON, nullable=False),
        sa.Column("payload", sa.LargeBinary, nullable=False))


def downgrade() -> None:
    if op.get_bind().exec_driver_sql("SELECT 1 FROM suspended LIMIT 1").first():
        raise RuntimeError("Resume or discard saved workspaces before downgrading")
    op.drop_table("suspended")
