"""Export runs count the tracks whose missing STREAMINFO MD5 was filled

``exportrun.md5_filled``: how many FLAC files were re-encoded losslessly to get a real MD5 (the
FLAC destination option ``fill_md5`` lives in the JSON blob of the profile and defaults to on).

Revision ID: 0021
Revises: 0020
"""
import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # (the table is rebuilt: keep the AUTOINCREMENT of 0005, an id is never reused)
    with op.batch_alter_table("exportrun", table_kwargs={"sqlite_autoincrement": True}) as b:
        b.add_column(sa.Column("md5_filled", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("exportrun", table_kwargs={"sqlite_autoincrement": True}) as b:
        b.drop_column("md5_filled")
