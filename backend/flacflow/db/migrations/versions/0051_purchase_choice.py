"""Library comparison decisions live with the purchase."""
import sqlalchemy as sa
from alembic import op

revision = "0051"
down_revision = "0050"


def upgrade() -> None:
    op.add_column("album", sa.Column("purchase_choice", sa.JSON))


def downgrade() -> None:
    op.drop_column("album", "purchase_choice")
