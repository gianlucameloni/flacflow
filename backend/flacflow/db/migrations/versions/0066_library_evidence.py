"""Local album identifiers and multilingual family keys, populated on refresh."""
import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"


def upgrade() -> None:
    op.create_table("libraryevidence",
                    sa.Column("album_id", sa.Integer(), sa.ForeignKey("libraryalbum.id", ondelete="CASCADE"), primary_key=True),
                    sa.Column("value", sa.String(), primary_key=True))
    op.create_index("ix_libraryevidence_value", "libraryevidence", ["value"])


def downgrade() -> None:
    op.drop_table("libraryevidence")
