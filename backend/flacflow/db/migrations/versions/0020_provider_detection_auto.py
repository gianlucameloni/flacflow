"""Provider detection and automatic mode (DESIGN 14.10, 14.11)

Hints move to a richer shape (``tags`` list, file / folder / ZIP patterns) kept in the same JSON
column; the legacy ``path_regex`` / ``tag_key`` / ``tag_regex`` are converted and the built-in
providers get conservative hints when they have none. ``provider.auto`` holds the automatic mode
options, ``album.provider_reason`` why a provider was assigned, ``workspace.automatic`` marks the
internal workspace of an automatic job, ``historyrun.automatic`` / ``auto_outcome`` the
informational entry of an automatic run.

Revision ID: 0020
Revises: 0019
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

BUILTIN_HINTS = {
    "OTOTOY": {"tags": [{"key": "", "regex": "ototoy"}], "file_regex": r"^\d+_\d+_", "folder_regex": "", "zip_regex": ""},
    "Bandcamp": {"tags": [{"key": "COMMENT", "regex": r"bandcamp\.com"}], "file_regex": "", "folder_regex": "",
                 "zip_regex": r"^.+ - .+\.zip$"},
    "HDtracks": {"tags": [{"key": "", "regex": "hdtracks"}], "file_regex": "", "folder_regex": "", "zip_regex": ""},
    "Qobuz": {"tags": [{"key": "", "regex": "qobuz"}], "file_regex": "", "folder_regex": "", "zip_regex": ""},
}
EMPTY = {"tags": [], "file_regex": "", "folder_regex": "", "zip_regex": ""}


def _convert(raw: dict) -> dict:
    out = {**EMPTY, "tags": [dict(t) for t in raw.get("tags") or []]}
    for k in ("file_regex", "folder_regex", "zip_regex"):
        out[k] = str(raw.get(k) or "")
    if raw.get("path_regex") and not out["folder_regex"]:
        out["folder_regex"] = str(raw["path_regex"])
    if raw.get("tag_regex") and not out["tags"]:
        out["tags"] = [{"key": str(raw.get("tag_key") or ""), "regex": str(raw["tag_regex"])}]
    return out


def upgrade() -> None:
    # plain ADD COLUMN (no table rebuild: the AUTOINCREMENT of workspace / historyrun stays, and
    # no foreign key child row is ever in the way)
    op.add_column("workspace", sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("album", sa.Column("provider_reason", sa.String(), nullable=True))
    op.add_column("provider", sa.Column("auto", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("historyrun", sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("historyrun", sa.Column("auto_outcome", sa.String(), nullable=True))
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, name, hints FROM provider")).fetchall()
    for pid, name, hints in rows:
        raw = json.loads(hints) if isinstance(hints, str) else (hints or {})
        new = _convert(raw)
        legacy_empty = not any((raw.get("path_regex"), raw.get("tag_regex"), raw.get("tags"),
                                raw.get("file_regex"), raw.get("folder_regex"), raw.get("zip_regex")))
        if legacy_empty and name in BUILTIN_HINTS:
            new = json.loads(json.dumps(BUILTIN_HINTS[name]))
        elif name == "Bandcamp" and new["tags"] == [{"key": "COMMENT", "regex": "bandcamp"}]:
            new["tags"] = BUILTIN_HINTS["Bandcamp"]["tags"]  # the old seed, tightened to the domain
            new["zip_regex"] = new["zip_regex"] or BUILTIN_HINTS["Bandcamp"]["zip_regex"]
        conn.execute(sa.text("UPDATE provider SET hints = :h WHERE id = :i"), {"h": json.dumps(new), "i": pid})


def downgrade() -> None:
    # (plain DROP COLUMN, SQLite 3.35+: no table rebuild, so no foreign key trouble)
    for table, col in (
        ("historyrun", "auto_outcome"), ("historyrun", "automatic"), ("provider", "auto"),
        ("album", "provider_reason"), ("workspace", "automatic"),
    ):
        op.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
