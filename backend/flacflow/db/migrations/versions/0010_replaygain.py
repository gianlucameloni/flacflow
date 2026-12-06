"""ReplayGain: per-destination profile option, measurement cache, run report (DESIGN 12.3)

Revision ID: 0010
Revises: 0009
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "replaygaincache",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    with op.batch_alter_table("exportrun") as b:
        b.add_column(sa.Column("replaygain_report", sa.JSON(), nullable=True))
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, flac, mp3 FROM exportprofile")).fetchall()
    for pid, flac, mp3 in rows:
        out = []
        for raw in (flac, mp3):
            d = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
            d.setdefault("replaygain", "off")
            out.append(json.dumps(d))
        conn.execute(
            sa.text("UPDATE exportprofile SET flac = :f, mp3 = :m WHERE id = :i"),
            {"f": out[0], "m": out[1], "i": pid},
        )


def downgrade() -> None:
    with op.batch_alter_table("exportrun") as b:
        b.drop_column("replaygain_report")
    op.drop_table("replaygaincache")
