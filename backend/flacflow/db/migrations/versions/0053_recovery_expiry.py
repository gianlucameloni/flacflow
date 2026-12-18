"""Fixed expiry for newly protected overwrites."""
import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"


def upgrade() -> None:
    op.add_column("activity", sa.Column("expires", sa.String))


def downgrade() -> None:
    op.drop_column("activity", "expires")
