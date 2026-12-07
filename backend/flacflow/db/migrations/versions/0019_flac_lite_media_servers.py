"""FLAC ridotto destination and media servers (DESIGN 14.8, 14.9)

The fourth destination lives in the JSON blob ``exportprofile.flac_lite``; an empty blob means
"all defaults, disabled", so existing profiles keep exporting exactly what they did. Media servers
get their own table, and an export run keeps the report of their scans (``media_report``).

Revision ID: 0019
Revises: 0018
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("exportprofile") as b:
        b.add_column(sa.Column("flac_lite", sa.JSON(), nullable=False, server_default="{}"))
    # (the table is rebuilt: keep the AUTOINCREMENT of 0005, an id is never reused)
    with op.batch_alter_table("exportrun", table_kwargs={"sqlite_autoincrement": True}) as b:
        b.add_column(sa.Column("media_report", sa.JSON(), nullable=True))
    op.create_table(
        "mediaserver",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False, server_default="navidrome"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("destinations", sa.JSON(), nullable=False),
        sa.Column("path_map", sa.JSON(), nullable=False),
        sa.Column("timeout", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_at", sa.DateTime(), nullable=True),
        sa.Column("last_ok", sa.Boolean(), nullable=True),
        sa.Column("last_message", sa.String(), nullable=True),
    )
    op.create_index("ix_mediaserver_name", "mediaserver", ["name"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_mediaserver_name", table_name="mediaserver")
    op.drop_table("mediaserver")
    with op.batch_alter_table("exportrun", table_kwargs={"sqlite_autoincrement": True}) as b:
        b.drop_column("media_report")
    with op.batch_alter_table("exportprofile") as b:
        b.drop_column("flac_lite")
