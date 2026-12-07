"""stateless review (DESIGN 14): history is informational, purchases keep no memory

Drops the export audit columns of the history (14.4), the "previous exports in other paths"
report of the runs (14.2) and the table of seen purchases (14.6), plus the settings that only
those features used. The history retention setting (14.5) lives in ``appsetting`` and defaults to
90 days in code, so there is nothing to seed.

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("historyfile") as b:
        b.drop_index("ix_historyfile_audit_state")
        b.drop_column("audit_state")
        b.drop_column("audit_at")
        b.drop_column("audit_detail")
    # (the table is rebuilt: keep the AUTOINCREMENT of 0005, an id is never reused)
    with op.batch_alter_table("exportrun", table_kwargs={"sqlite_autoincrement": True}) as b:
        b.drop_column("previous_report")
    op.drop_index("ix_seenpurchase_path", table_name="seenpurchase")
    op.drop_table("seenpurchase")
    op.execute("DELETE FROM appsetting WHERE key IN ('audit_last', 'purchases_baseline_done')")


def downgrade() -> None:
    op.create_table(
        "seenpurchase",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False, server_default="folder"),
        sa.Column("status", sa.String(), nullable=False, server_default="new"),
        sa.Column("first_seen", sa.DateTime(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("flac_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("albums", sa.JSON(), nullable=False),
    )
    op.create_index("ix_seenpurchase_path", "seenpurchase", ["path"], unique=True)
    with op.batch_alter_table("exportrun") as b:
        b.add_column(sa.Column("previous_report", sa.JSON(), nullable=True))
    with op.batch_alter_table("historyfile") as b:
        b.add_column(sa.Column("audit_state", sa.String(), nullable=True))
        b.add_column(sa.Column("audit_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("audit_detail", sa.String(), nullable=True))
        b.create_index("ix_historyfile_audit_state", ["audit_state"])
