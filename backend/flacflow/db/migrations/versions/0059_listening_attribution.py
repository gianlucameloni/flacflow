"""Preserve pre-profile listening events together under the initial listener."""

import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"


def upgrade() -> None:
    with op.batch_alter_table("librarylisten") as batch:
        batch.add_column(sa.Column("profile_id", sa.Integer(), nullable=False, server_default="1"))
        batch.create_foreign_key("fk_listen_profile", "listeningprofile", ["profile_id"], ["id"])
        batch.create_index("ix_librarylisten_profile_id", ["profile_id"])


def downgrade() -> None:
    with op.batch_alter_table("librarylisten") as batch:
        batch.drop_index("ix_librarylisten_profile_id")
        batch.drop_constraint("fk_listen_profile", type_="foreignkey")
        batch.drop_column("profile_id")
