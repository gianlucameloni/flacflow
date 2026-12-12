"""Store the inputs and output hashes needed to recover an interrupted export."""
import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("exportrun", sa.Column("recovery_inputs", sa.JSON(), nullable=True))
    op.add_column("exportitem", sa.Column("output_sha256", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("exportitem", "output_sha256")
    op.drop_column("exportrun", "recovery_inputs")
