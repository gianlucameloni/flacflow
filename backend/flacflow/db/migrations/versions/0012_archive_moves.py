"""Archive of originals: persistent move records (DESIGN 12.7)

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "archivemove",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("moved_at", sa.DateTime(), nullable=False),
        sa.Column("export_run_id", sa.Integer(), nullable=True),
        sa.Column("history_run_id", sa.Integer(), nullable=True),
        sa.Column("workspace_rel", sa.String(), nullable=False, server_default=""),
        sa.Column("src_rel", sa.String(), nullable=False, server_default=""),
        sa.Column("is_dir", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("archived_path", sa.String(), nullable=False, server_default=""),
        sa.Column("archive_dir", sa.String(), nullable=False, server_default=""),
        sa.Column("archive_rel", sa.String(), nullable=False, server_default=""),
        sa.Column("files", sa.Integer(), nullable=False, server_default="0"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_archivemove_history_run_id", "archivemove", ["history_run_id"])
    op.create_index("ix_archivemove_src_rel", "archivemove", ["src_rel"])
    op.create_index("ix_archivemove_archive_rel", "archivemove", ["archive_rel"])
    with op.batch_alter_table("exportrun") as b:
        b.add_column(sa.Column("hist_run_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("exportrun") as b:
        b.drop_column("hist_run_id")
    op.drop_table("archivemove")
