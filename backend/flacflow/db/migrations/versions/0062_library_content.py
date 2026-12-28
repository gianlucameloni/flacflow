"""Backfill exact file identities on the next Library scan."""
import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"


def upgrade() -> None:
    op.add_column("librarytrack", sa.Column("content_sha256", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("librarytrack") as batch:
        batch.drop_column("content_sha256")
