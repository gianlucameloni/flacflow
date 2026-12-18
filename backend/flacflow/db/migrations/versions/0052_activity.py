"""Filesystem operations have a lifetime independent from export reports."""
import sqlalchemy as sa
from alembic import op

revision = "0052"
down_revision = "0051"


def upgrade() -> None:
    op.create_table("activity",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("batch", sa.String, nullable=False, index=True),
        sa.Column("created", sa.String, nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("src", sa.String, nullable=False),
        sa.Column("dest", sa.String, nullable=False),
        sa.Column("before", sa.String, nullable=False),
        sa.Column("after", sa.String, nullable=False),
        sa.Column("signature", sa.String, nullable=False),
        sa.Column("backup", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sqlite_autoincrement=True)


def downgrade() -> None:
    op.drop_table("activity")
