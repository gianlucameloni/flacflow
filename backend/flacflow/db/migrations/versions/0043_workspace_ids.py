"""Preserve track and album identities across workspace changes for stale clients."""

from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def _rebuild(autoincrement: bool) -> None:
    for table in ("album", "track"):
        with op.batch_alter_table(
            table, recreate="always", table_kwargs={"sqlite_autoincrement": autoincrement}
        ):
            pass


def upgrade() -> None:
    _rebuild(True)


def downgrade() -> None:
    _rebuild(False)
