"""persistent export history, previous-export report, Processati removal (DESIGN 12.5)

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "historyrun",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("workspace_rel", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("profile_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("destinations", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "historyfile",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("kind", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("destination", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("dest_path", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("src_rel", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("src_size", sa.Integer(), nullable=False),
        sa.Column("src_md5", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("album_folder_rel", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("album_title", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("album_artist", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("removed_at", sa.DateTime(), nullable=True),
        sa.Column("removed_reason", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["historyrun.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_historyfile_run_id", "historyfile", ["run_id"])
    op.create_index("ix_historyfile_src_rel", "historyfile", ["src_rel"])
    op.create_index("ix_historyfile_src_md5", "historyfile", ["src_md5"])
    op.create_index("ix_historyfile_album_folder_rel", "historyfile", ["album_folder_rel"])
    op.create_index("ix_historyfile_dest_path", "historyfile", ["destination", "dest_path"])
    with op.batch_alter_table("exportrun") as b:
        b.add_column(sa.Column("previous_report", sa.JSON(), nullable=True))
    # the "Processati" folder no longer exists: drop its stored setting
    op.execute("DELETE FROM appsetting WHERE key = 'processed_dir'")


def downgrade() -> None:
    with op.batch_alter_table("exportrun") as b:
        b.drop_column("previous_report")
    op.drop_table("historyfile")
    op.drop_table("historyrun")
