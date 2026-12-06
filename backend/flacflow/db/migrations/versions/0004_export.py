"""export: encoder/export profiles, app settings, export runs and items

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "appsetting",
        sa.Column("key", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "encoderprofile",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("mode", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("vbr_quality", sa.Integer(), nullable=False),
        sa.Column("min_bitrate", sa.Integer(), nullable=False),
        sa.Column("max_bitrate", sa.Integer(), nullable=False),
        sa.Column("bitrate", sa.Integer(), nullable=False),
        sa.Column("crc", sa.Boolean(), nullable=False),
        sa.Column("id3_version", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("id3v1", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_encoderprofile_name"), "encoderprofile", ["name"], unique=True)
    op.create_table(
        "exportprofile",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("flac", sa.JSON(), nullable=False),
        sa.Column("mp3", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_exportprofile_name"), "exportprofile", ["name"], unique=True)
    op.create_table(
        "exportrun",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("profile_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("destinations", sa.JSON(), nullable=False),
        sa.Column("policy", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("error", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("cleanup", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "exportitem",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("album_id", sa.Integer(), nullable=True),
        sa.Column("album_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=True),
        sa.Column("kind", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("destination", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("src_rel", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("path", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("message", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["exportrun.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_exportitem_run_id"), "exportitem", ["run_id"], unique=False)
    op.create_index("ix_exportitem_run_status", "exportitem", ["run_id", "status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_exportitem_run_status", table_name="exportitem")
    op.drop_index(op.f("ix_exportitem_run_id"), table_name="exportitem")
    op.drop_table("exportitem")
    op.drop_table("exportrun")
    op.drop_index(op.f("ix_exportprofile_name"), table_name="exportprofile")
    op.drop_table("exportprofile")
    op.drop_index(op.f("ix_encoderprofile_name"), table_name="encoderprofile")
    op.drop_table("encoderprofile")
    op.drop_table("appsetting")
