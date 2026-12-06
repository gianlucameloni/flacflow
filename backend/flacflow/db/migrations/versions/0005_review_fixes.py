"""review fixes: export-time digests on items, AUTOINCREMENT ids for workspace / exportrun

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("exportitem") as batch:
        batch.add_column(sa.Column("track_digest", sa.String(), nullable=True))
        batch.add_column(sa.Column("src_size", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("src_mtime_ns", sa.BigInteger(), nullable=True))
    # SQLite cannot add AUTOINCREMENT in place: the tables are rebuilt (same ids). Children
    # reference them; ``run_migrations`` runs with foreign_keys=OFF and verifies afterwards.
    for table in ("workspace", "exportrun"):
        with op.batch_alter_table(
            table, recreate="always", table_kwargs={"sqlite_autoincrement": True}
        ):
            pass


def downgrade() -> None:
    with op.batch_alter_table("exportitem") as batch:
        batch.drop_column("src_mtime_ns")
        batch.drop_column("src_size")
        batch.drop_column("track_digest")
