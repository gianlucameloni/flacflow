"""findings kept as is: workspace-scoped dismissals (DESIGN 18.9)

Revision ID: 0026
Revises: 0025
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "findingdismissal",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_findingdismissal_workspace_id", "findingdismissal", ["workspace_id"])
    op.create_index("ix_findingdismissal_album_key", "findingdismissal", ["album_id", "key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_findingdismissal_album_key", table_name="findingdismissal")
    op.drop_index("ix_findingdismissal_workspace_id", table_name="findingdismissal")
    op.drop_table("findingdismissal")
