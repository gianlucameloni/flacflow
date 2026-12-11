"""the online release picked for an album: workspace-scoped (DESIGN 18.19)

Revision ID: 0030
Revises: 0029
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "albumrelease",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=False),
        sa.Column("release", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_albumrelease_workspace_id", "albumrelease", ["workspace_id"])
    op.create_index("ix_albumrelease_album_id", "albumrelease", ["album_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_albumrelease_album_id", table_name="albumrelease")
    op.drop_index("ix_albumrelease_workspace_id", table_name="albumrelease")
    op.drop_table("albumrelease")
