"""Command after export: the run keeps the report of the scripts (DESIGN 17.10)

``exportrun.hook_report`` (JSON, nullable): per script outcome, exit code, duration and the tail of
its output. The hook settings live in ``appsetting`` (key ``hooks``); the ALAC codec and the checksum
option live in the JSON blobs of the export profile (``opus.codec``, ``flac.checksums``,
``flac_lite.checksums``) and default to the old behaviour, so existing profiles do not change.

Revision ID: 0023
Revises: 0022
"""
import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # (the table is rebuilt: keep the AUTOINCREMENT of 0005, an id is never reused)
    with op.batch_alter_table("exportrun", table_kwargs={"sqlite_autoincrement": True}) as b:
        b.add_column(sa.Column("hook_report", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("exportrun", table_kwargs={"sqlite_autoincrement": True}) as b:
        b.drop_column("hook_report")
