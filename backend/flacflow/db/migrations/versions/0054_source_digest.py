"""Remember the source bytes used for each exported track."""
import sqlalchemy as sa
from alembic import op

revision = "0054"
down_revision = "0053"


def upgrade() -> None:
    op.add_column("exportitem", sa.Column("source_sha256", sa.String))


def downgrade() -> None:
    op.drop_column("exportitem", "source_sha256")
