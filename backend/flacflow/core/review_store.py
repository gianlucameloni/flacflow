"""Local, disposable results. Only completed checks reach disk."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import zlib
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi.encoders import jsonable_encoder

log = logging.getLogger(__name__)
PAGE = 500
LIMIT = 20


def pack(value: object) -> bytes:
    return zlib.compress(json.dumps(value, default=jsonable_encoder, separators=(",", ":")).encode(), 1)


def unpack(blob: bytes):
    return json.loads(zlib.decompress(blob))


class ReviewStore:
    """Keep summary reads cheap even when a library has hundreds of thousands of files."""

    def __init__(self, path: Path, minutes: int) -> None:
        self.path = path
        self.minutes = minutes
        with self.connect() as db:
            db.executescript("""
                PRAGMA auto_vacuum = FULL;
                CREATE TABLE IF NOT EXISTS results (
                    id TEXT PRIMARY KEY, category TEXT NOT NULL, workspace INTEGER,
                    finished REAL NOT NULL, summary TEXT NOT NULL, context BLOB NOT NULL,
                    identity TEXT UNIQUE, payload BLOB
                );
                CREATE TABLE IF NOT EXISTS pages (
                    result TEXT REFERENCES results(id) ON DELETE CASCADE,
                    number INTEGER, data BLOB NOT NULL, PRIMARY KEY(result, number)
                );
            """)
        self.prune()

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def cutoff(self) -> float:
        return time.time() - self.minutes * 60

    def set_minutes(self, minutes: int) -> None:
        # Extending the window must not bring back rows awaiting the next sweep.
        with self.connect() as db:
            db.execute("DELETE FROM results WHERE finished <= ?", (time.time() - min(minutes, self.minutes) * 60,))
        self.minutes = minutes

    def maintain(self, stop: threading.Event) -> None:
        while not stop.wait(60):
            try:
                self.prune()
            except sqlite3.Error:
                log.exception("Could not prune recent checks")

    def prune(self) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM results WHERE finished <= ?", (self.cutoff(),))

    def save(self, summary: dict, context: dict, *, rows: list | None = None,
             identity: str | None = None, payload: dict | None = None) -> None:
        category = "preview" if identity else "report"
        # Compress before taking the write lock. Readers fetch at most two adjacent pages.
        pages = [pack(rows[i:i + PAGE]) for i in range(0, len(rows), PAGE)] if rows else []
        extra = pack(payload) if payload is not None else None
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?,?,?)", (
                summary["id"], category, summary["workspace"], time.time(),
                json.dumps(summary), pack(context), identity, extra,
            ))
            db.executemany("INSERT INTO pages VALUES (?,?,?)",
                           ((summary["id"], i, data) for i, data in enumerate(pages)))
            db.execute("""DELETE FROM results WHERE rowid IN (
                SELECT rowid FROM results WHERE category = ?
                ORDER BY finished DESC, rowid DESC LIMIT -1 OFFSET ?)""", (category, LIMIT))

    def recent(self, workspace: int | None, details: bool) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("""SELECT summary, CASE WHEN ? AND category='preview' THEN context END
                FROM results WHERE finished > ? AND (workspace IS NULL OR workspace = ?)""",
                              (details, self.cutoff(), workspace))
            jobs = [{**json.loads(summary), **(unpack(context) if context else {})} for summary, context in rows]
            return [job for job in jobs if job["kind"] != "archive"]

    def preview(self, identity: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT id, payload FROM results WHERE identity=? AND finished > ?",
                             (identity, self.cutoff())).fetchone()
        if not row:
            return None
        return {"id": row[0], **unpack(row[1])}

    def discard(self, key: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM results WHERE id=?", (key,))

    def report(self, key: str, workspace: int | None, offset: int) -> dict | None:
        number, start = divmod(offset, PAGE)
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("""SELECT summary, CASE WHEN ?=0 THEN context END FROM results
                WHERE id=? AND category='report' AND finished > ?
                AND (workspace IS NULL OR workspace=?)""", (offset, key, self.cutoff(), workspace)).fetchone()
            if not row:
                return None
            chunks = db.execute("""SELECT data FROM pages WHERE result=? AND number BETWEEN ? AND ?
                ORDER BY number""", (key, number, number + 1)).fetchall()
        rows = [item for chunk, in chunks for item in unpack(chunk)]
        return {**json.loads(row[0]), "context": unpack(row[1]) if row[1] else None,
                "rows": rows[start:start + PAGE], "more": len(rows) > start + PAGE}
