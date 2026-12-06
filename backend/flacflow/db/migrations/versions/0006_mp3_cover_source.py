"""MP3 cover default = original: the seeded "Standard" profile switches from max 1000 px to source

Only the profile still carrying exactly the old seed (``max`` + 1000 px) is touched; profiles the
user modified are left alone. Fresh installs get the new default from the seed.

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

profile = sa.table(
    "exportprofile",
    sa.column("id", sa.Integer),
    sa.column("name", sa.String),
    sa.column("mp3", sa.JSON),
)


def upgrade() -> None:
    conn = op.get_bind()
    row = conn.execute(sa.select(profile.c.id, profile.c.mp3).where(profile.c.name == "Standard")).first()
    if row is None:
        return
    mp3 = row.mp3
    if isinstance(mp3, str):
        import json

        mp3 = json.loads(mp3)
    if isinstance(mp3, dict) and mp3.get("cover_mode") == "max" and mp3.get("cover_max_px") == 1000:
        conn.execute(
            sa.update(profile).where(profile.c.id == row.id).values(mp3={**mp3, "cover_mode": "source"})
        )


def downgrade() -> None:
    pass
