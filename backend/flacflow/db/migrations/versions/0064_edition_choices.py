"""Keep edition decisions across index refreshes."""
import sqlalchemy as sa
from alembic import op

revision = "0064"
down_revision = "0063"


def upgrade() -> None:
    op.create_table("editioncopy",
                    sa.Column("id", sa.String(), primary_key=True),
                    sa.Column("family", sa.String(), nullable=False),
                    sa.Column("edition", sa.String(), nullable=False),
                    sa.Column("album_id", sa.Integer(), sa.ForeignKey("libraryalbum.id", ondelete="SET NULL"), unique=True),
                    sa.Column("digest", sa.String(), nullable=False),
                    sa.Column("label", sa.String(), nullable=False))
    op.create_index("ix_editioncopy_family", "editioncopy", ["family"])
    op.create_table("editionrejection",
                    sa.Column("left_id", sa.String(), primary_key=True),
                    sa.Column("right_id", sa.String(), primary_key=True))
    op.create_table("editionfavorite",
                    sa.Column("profile_id", sa.Integer(), sa.ForeignKey("listeningprofile.id", ondelete="CASCADE"), primary_key=True),
                    sa.Column("family", sa.String(), primary_key=True),
                    sa.Column("copy_id", sa.String(), nullable=False))


def downgrade() -> None:
    for name in ("editionfavorite", "editionrejection", "editioncopy"):
        op.drop_table(name)
