"""export audit, audio MD5 of the tracks, Opus/AAC destination (DESIGN 13.9-13.11)

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("historyfile") as b:
        b.add_column(sa.Column("audit_state", sa.String(), nullable=True))
        b.add_column(sa.Column("audit_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("audit_detail", sa.String(), nullable=True))
        b.create_index("ix_historyfile_audit_state", ["audit_state"])
    with op.batch_alter_table("track") as b:
        b.add_column(sa.Column("audio_md5", sa.String(), nullable=True))
    # the third destination exists but is off: an empty blob means "all defaults, disabled"
    with op.batch_alter_table("exportprofile") as b:
        b.add_column(sa.Column("opus", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    with op.batch_alter_table("exportprofile") as b:
        b.drop_column("opus")
    with op.batch_alter_table("track") as b:
        b.drop_column("audio_md5")
    with op.batch_alter_table("historyfile") as b:
        b.drop_index("ix_historyfile_audit_state")
        b.drop_column("audit_state")
        b.drop_column("audit_at")
        b.drop_column("audit_detail")
