"""Preserve a restorable SQLite database before changing its schema."""

import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection

from ..i18n import Msg, render

log = logging.getLogger("flacflow")


class RecoveryError(RuntimeError):
    """Startup stopped before Alembic could change the schema."""


def _snapshot(database: Path, folder: Path, revision: str) -> Path:
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.is_junction():
        raise OSError(render(Msg("launcher.snapshot_link"), "en"))
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    with NamedTemporaryFile(dir=folder, prefix=f"before-{revision}-{stamp}-", suffix=".part", delete=False) as file:
        temporary = Path(file.name)
    try:
        # The migration connection owns BEGIN IMMEDIATE. Backing up from that same
        # connection would wait on its own write lock. A second reader includes WAL data.
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source, closing(
            sqlite3.connect(temporary)
        ) as target:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            if target.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError(render(Msg("launcher.snapshot_invalid"), "en"))
        return temporary.rename(temporary.with_suffix(".db"))
    finally:
        temporary.unlink(missing_ok=True)


def protect_upgrade(conn: Connection, cfg: Config) -> Path | None:
    """Called under the migration write lock, before any DDL."""
    revisions = MigrationContext.configure(conn).get_current_heads()
    if not revisions:
        return None
    scripts = ScriptDirectory.from_config(cfg)
    head = scripts.get_current_head()
    if revisions == (head,):
        return None
    database = Path(conn.exec_driver_sql("PRAGMA database_list").first()[2])
    if len(revisions) != 1 or revisions[0] not in {r.revision for r in scripts.walk_revisions()}:
        raise RecoveryError(render(Msg("launcher.unknown_schema", revision=", ".join(revisions), path=database), "en"))
    folder = database.parent / "migration-backups"
    try:
        backup = _snapshot(database, folder, revisions[0])
    except (OSError, sqlite3.Error) as exc:
        raise RecoveryError(render(Msg("launcher.snapshot_failed", path=folder, reason=str(exc)), "en")) from exc
    log.info("Database backup before migration from %s to %s saved to %s", revisions[0], head, backup)
    return backup
