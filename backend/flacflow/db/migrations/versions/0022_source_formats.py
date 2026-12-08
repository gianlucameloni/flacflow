"""Other lossless and DSD sources converted to FLAC in staging (DESIGN 17.2)

``track.src_format`` (None for a plain FLAC), ``track.staged_path`` (the converted FLAC the
workspace reads) and ``track.conversion`` (details: kind, note, rates).

Revision ID: 0022
Revises: 0021
"""
import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("track") as b:
        b.add_column(sa.Column("src_format", sa.String(), nullable=True))
        b.add_column(sa.Column("staged_path", sa.String(), nullable=True))
        b.add_column(sa.Column("conversion", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("track") as b:
        b.drop_column("conversion")
        b.drop_column("staged_path")
        b.drop_column("src_format")
