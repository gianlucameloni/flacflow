"""Tag schema (DESIGN 18.16): the Common ``tag_whitelist`` and ``check_required`` follow one schema

The schema (setting ``tag_schema``) is built from what the Common pipeline already says, so nothing changes
silently: the required tags are the union of its enabled ``check_required`` rules, the recommended tags are the
default ones (GENRE, ORIGINALDATE, LABEL) plus whatever its whitelists kept beyond the required and the tags the
tools manage. Those rules get ``from_schema: true`` (their own tag list is then ignored); a rule of a provider's own
pipeline keeps its list. The schema is not touched when one already exists. The downgrade turns ``from_schema`` off.

Revision ID: 0029
Revises: 0028
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

DEFAULT_REQUIRED = ["ALBUM", "ALBUMARTIST", "ARTIST", "DATE", "DISCNUMBER", "DISCTOTAL", "TITLE", "TRACKNUMBER", "TRACKTOTAL"]
DEFAULT_RECOMMENDED = ["GENRE", "ORIGINALDATE", "LABEL"]
MANAGED = {
    t.casefold()
    for t in (
        "ALBUMARTISTSORT", "ARTISTSORT", "COMPILATION", "LYRICS", "SYNCEDLYRICS",
        "ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL",
    )
}


def _params(raw) -> dict:  # noqa: ANN001
    return json.loads(raw) if isinstance(raw, str) else dict(raw or {})


def _up(tags) -> list[str]:  # noqa: ANN001
    out: list[str] = []
    for t in tags or []:
        t = str(t).strip().upper()
        if t and t not in out:
            out.append(t)
    return out


def upgrade() -> None:
    conn = op.get_bind()
    rules = conn.execute(
        sa.text("SELECT id, type, params, enabled FROM rule WHERE pipeline = 'common' AND type IN ('check_required', 'tag_whitelist')")
    ).fetchall()
    required: list[str] = []
    kept: list[str] = []
    for _, typ, raw, enabled in rules:
        tags = _up(_params(raw).get("tags"))
        if typ == "check_required" and enabled:
            required += [t for t in tags if t not in required]
        elif typ == "tag_whitelist":
            kept += [t for t in tags if t not in kept]
    if not required:
        required = list(DEFAULT_REQUIRED)
    recommended = list(DEFAULT_RECOMMENDED)
    for t in kept:
        if t not in required and t not in recommended and t.casefold() not in MANAGED:
            recommended.append(t)
    recommended = [t for t in recommended if t not in required]
    exists = conn.execute(sa.text("SELECT 1 FROM appsetting WHERE key = 'tag_schema'")).fetchone()
    if not exists:
        conn.execute(
            sa.text("INSERT INTO appsetting (key, value) VALUES ('tag_schema', :v)"),
            {"v": json.dumps({"required": required, "recommended": recommended})},
        )
    for rid, typ, raw, _ in rules:
        params = _params(raw)
        params["from_schema"] = True
        if typ == "check_required":
            params.setdefault("recommended", list(recommended))
        conn.execute(sa.text("UPDATE rule SET params = :p WHERE id = :i"), {"p": json.dumps(params), "i": rid})


def downgrade() -> None:
    conn = op.get_bind()
    for rid, raw in conn.execute(
        sa.text("SELECT id, params FROM rule WHERE type IN ('check_required', 'tag_whitelist')")
    ).fetchall():
        params = _params(raw)
        if params.pop("from_schema", None) is not None:
            conn.execute(sa.text("UPDATE rule SET params = :p WHERE id = :i"), {"p": json.dumps(params), "i": rid})
