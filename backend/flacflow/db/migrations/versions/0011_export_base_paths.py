"""Configurable export base paths (DESIGN 12.6)

Profiles get a ``base_path`` per destination (the legacy root), history rows store the absolute
destination path plus the base path they were written under, export items remember their base.

Revision ID: 0011
Revises: 0010
"""
import json
import os
import posixpath

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _legacy_roots() -> dict[str, str]:
    cfg = op.get_context().config
    given = cfg.attributes.get("legacy_roots") if cfg is not None else None
    if given:
        return {k: os.path.normpath(str(v)) for k, v in given.items()}
    from flacflow.settings import Settings

    s = Settings()
    return {"flac": os.path.normpath(str(s.default_base("flac"))),
            "mp3": os.path.normpath(str(s.default_base("mp3")))}


def upgrade() -> None:
    roots = _legacy_roots()
    with op.batch_alter_table("historyfile") as b:
        b.add_column(sa.Column("base_path", sa.String(), nullable=False, server_default=""))
    with op.batch_alter_table("exportitem") as b:
        b.add_column(sa.Column("base_path", sa.String(), nullable=False, server_default=""))
    conn = op.get_bind()
    for pid, flac, mp3 in conn.execute(sa.text("SELECT id, flac, mp3 FROM exportprofile")).fetchall():
        out = []
        for raw, d in ((flac, "flac"), (mp3, "mp3")):
            cfg = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
            if not cfg.get("base_path"):
                cfg["base_path"] = roots[d]
            out.append(json.dumps(cfg))
        conn.execute(
            sa.text("UPDATE exportprofile SET flac = :f, mp3 = :m WHERE id = :i"),
            {"f": out[0], "m": out[1], "i": pid},
        )
    for hid, dest, rel in conn.execute(sa.text("SELECT id, destination, dest_path FROM historyfile")).fetchall():
        base = roots.get(dest, roots["flac"])
        if rel.startswith("/"):
            continue
        conn.execute(
            sa.text("UPDATE historyfile SET dest_path = :p, base_path = :b WHERE id = :i"),
            {"p": posixpath.join(base, rel), "b": base, "i": hid},
        )
    for iid, dest in conn.execute(sa.text("SELECT id, destination FROM exportitem")).fetchall():
        conn.execute(
            sa.text("UPDATE exportitem SET base_path = :b WHERE id = :i"),
            {"b": roots.get(dest, roots["flac"]), "i": iid},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for hid, base, path in conn.execute(sa.text("SELECT id, base_path, dest_path FROM historyfile")).fetchall():
        if base and path.startswith(base.rstrip("/") + "/"):
            conn.execute(
                sa.text("UPDATE historyfile SET dest_path = :p WHERE id = :i"),
                {"p": path[len(base.rstrip("/")) + 1:], "i": hid},
            )
    with op.batch_alter_table("exportitem") as b:
        b.drop_column("base_path")
    with op.batch_alter_table("historyfile") as b:
        b.drop_column("base_path")
