"""Tag schema: an ordered ``album`` list (the album-wide tags), DESIGN 18.12 / 18.16

The album fields of the Edit panel, the tags ``check_consistency`` compares and the schema become one list. It is built
from the ``album_fields`` setting (or the default), every album tag the schema does not list yet joins ``recommended``
(the tags FlacFlow manages excepted) so the whitelist keeps what it kept, and the Common ``check_consistency`` rule
follows the schema (``from_schema: true``; a provider's own rule keeps its list). Nothing is removed.
The downgrade turns ``from_schema`` off on that rule (the schema keeps its ``album`` list, which older code ignores).

Revision ID: 0031
Revises: 0030
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

DEFAULT_ALBUM = ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "LABEL", "COMPILATION"]
DEFAULT_REQUIRED = ["ALBUM", "ALBUMARTIST", "ARTIST", "DATE", "DISCNUMBER", "DISCTOTAL", "TITLE", "TRACKNUMBER", "TRACKTOTAL"]
DEFAULT_RECOMMENDED = ["GENRE", "ORIGINALDATE", "LABEL"]
MANAGED = {
    "ALBUMARTISTSORT", "ARTISTSORT", "COMPILATION", "LYRICS", "SYNCEDLYRICS",
    "ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL",
}


def _load(raw):  # noqa: ANN001, ANN202
    return json.loads(raw) if isinstance(raw, str) else raw


def _up(tags) -> list[str]:  # noqa: ANN001
    out: list[str] = []
    for t in tags or []:
        t = str(t).strip().upper()
        if t and t not in out:
            out.append(t)
    return out


def upgrade() -> None:
    conn = op.get_bind()

    def setting(key):  # noqa: ANN001, ANN202
        row = conn.execute(sa.text("SELECT value FROM appsetting WHERE key = :k"), {"k": key}).fetchone()
        return None if row is None else _load(row[0])

    legacy = setting("album_fields")
    album = _up(legacy) if isinstance(legacy, list) else list(DEFAULT_ALBUM)
    schema = setting("tag_schema")
    if not isinstance(schema, dict):
        schema = {"required": list(DEFAULT_REQUIRED), "recommended": list(DEFAULT_RECOMMENDED)}
    required = _up(schema.get("required"))
    recommended = [t for t in _up(schema.get("recommended")) if t not in required]
    for t in album:
        if t not in required and t not in recommended and t not in MANAGED:
            recommended.append(t)
    new = json.dumps({"required": required, "recommended": recommended, "album": album})
    if conn.execute(sa.text("SELECT 1 FROM appsetting WHERE key = 'tag_schema'")).fetchone():
        conn.execute(sa.text("UPDATE appsetting SET value = :v WHERE key = 'tag_schema'"), {"v": new})
    else:
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('tag_schema', :v)"), {"v": new})
    for rid, raw in conn.execute(
        sa.text("SELECT id, params FROM rule WHERE pipeline = 'common' AND type = 'check_consistency'")
    ).fetchall():
        params = dict(_load(raw) or {})
        params["from_schema"] = True
        conn.execute(sa.text("UPDATE rule SET params = :p WHERE id = :i"), {"p": json.dumps(params), "i": rid})


def downgrade() -> None:
    conn = op.get_bind()
    for rid, raw in conn.execute(sa.text("SELECT id, params FROM rule WHERE type = 'check_consistency'")).fetchall():
        params = dict(_load(raw) or {})
        if params.pop("from_schema", None) is not None:
            conn.execute(sa.text("UPDATE rule SET params = :p WHERE id = :i"), {"p": json.dumps(params), "i": rid})
