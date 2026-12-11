"""Lossy sources (DESIGN 18.15)

``track.lossy`` (MP3 / AAC / Opus / Vorbis loaded as they are), ``track.codec``, ``track.bitrate`` (kbps),
``track.bitrate_mode`` (cbr | vbr | abr) and ``track.vbr_quality`` (LAME -V preset).

Revision ID: 0028
Revises: 0027
"""
import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("track") as b:
        b.add_column(sa.Column("lossy", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("codec", sa.String(), nullable=True))
        b.add_column(sa.Column("bitrate", sa.Integer(), nullable=True))
        b.add_column(sa.Column("bitrate_mode", sa.String(), nullable=True))
        b.add_column(sa.Column("vbr_quality", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("track") as b:
        b.drop_column("vbr_quality")
        b.drop_column("bitrate_mode")
        b.drop_column("bitrate")
        b.drop_column("codec")
        b.drop_column("lossy")
