"""International titles (DESIGN 18.10): the tag whitelists keep the four *_INTL tags

Every existing ``tag_whitelist`` rule gets ``ARTIST_INTL``, ``ALBUMARTIST_INTL``, ``ALBUM_INTL`` and
``TITLE_INTL`` appended to its tag list when they are missing (case-insensitive), so the international titles
chosen in the review panel are not stripped by the pipeline. The downgrade removes them again. The
``intl_titles`` export option needs no column: it lives in the JSON of the export profile.

Revision ID: 0027
Revises: 0026
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

TAGS = ("ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL")


def _rewrite(fn) -> None:  # noqa: ANN001
    conn = op.get_bind()
    for rid, raw in conn.execute(sa.text("SELECT id, params FROM rule WHERE type = 'tag_whitelist'")).fetchall():
        params = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        tags = params.get("tags")
        if not isinstance(tags, list):
            continue
        new = fn([str(t) for t in tags])
        if new != tags:
            conn.execute(
                sa.text("UPDATE rule SET params = :p WHERE id = :i"),
                {"p": json.dumps({**params, "tags": new}), "i": rid},
            )


def upgrade() -> None:
    def add(tags: list[str]) -> list[str]:
        have = {t.casefold() for t in tags}
        return [*tags, *(t for t in TAGS if t.casefold() not in have)]

    _rewrite(add)


def downgrade() -> None:
    drop = {t.casefold() for t in TAGS}
    _rewrite(lambda tags: [t for t in tags if t.casefold() not in drop])
