"""FLAC extra files off by default: empty ``extra_exts`` in every stored export profile (DESIGN 13.7)

Revision ID: 0017
Revises: 0016
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, flac FROM exportprofile")).fetchall()
    for rid, raw in rows:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        if not data:  # empty blob = all defaults, which are now "no extras"
            continue
        data["extra_exts"] = []
        conn.execute(
            sa.text("UPDATE exportprofile SET flac = :f WHERE id = :i"),
            {"f": json.dumps(data), "i": rid},
        )


def downgrade() -> None:
    # the previous extension lists are not recoverable; nothing to do
    pass
