"""Keep the indexed codec with new plays. Older reports have no format snapshot."""
import sqlalchemy as sa
from alembic import op

revision = "0061"
down_revision = "0060"


def upgrade() -> None:
    op.add_column("librarylisten", sa.Column("source_format", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("librarylisten") as batch:
        batch.drop_column("source_format")
