"""Configuration backup (DESIGN 14.12).

A backup is a pair of files in ``<config>/backups``, sharing a timestamp:

- ``flacflow-backup-YYYYMMDD-HHMMSS.db``: a consistent copy of the SQLite database, made with the
  sqlite3 backup API (safe while the app runs, WAL included);
- ``flacflow-backup-YYYYMMDD-HHMMSS.json``: the settings export (secrets only on request).

Each file is written under a temporary name and renamed. Retention keeps the last N complete pairs
and leaves standalone files available for recovery. The backup does not use the job slot; a lock keeps it from running twice at
once. It runs daily at a configurable time (container time zone) and on demand.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from ..i18n import LocalizedError, LocalizedValueError, Msg
from ..settings import Settings
from .export import profiles as prof

log = logging.getLogger("flacflow.backup")

SETTING_ENABLED = "backup_enabled"
SETTING_TIME = "backup_time"
SETTING_KEEP = "backup_keep"
SETTING_SECRETS = "backup_include_secrets"
SETTING_LAST = "backup_last"
DEFAULT_ENABLED = True
DEFAULT_TIME = "03:30"
DEFAULT_KEEP = 7
MAX_KEEP = 1000
PREFIX = "flacflow-backup-"
NAME_RE = re.compile(r"^flacflow-backup-(\d{8}-\d{6})$")
KINDS = {"db": ".db", "json": ".json"}
TICK_S = 30.0

# the keys of the "general" section of the settings document that belong to the backup
KEYS = {
    "backup_enabled": SETTING_ENABLED,
    "backup_time": SETTING_TIME,
    "backup_keep": SETTING_KEEP,
    "backup_include_secrets": SETTING_SECRETS,
}


class BackupError(LocalizedError, RuntimeError):
    pass


class BackupBusy(LocalizedError):
    """A backup is already running."""


# ------------------------------------------------------------------ settings


def validate_enabled(v: Any) -> bool:
    if not isinstance(v, bool):
        raise LocalizedValueError(Msg("backup.v.active"))
    return v


def validate_time(v: Any) -> str:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", v.strip()) if isinstance(v, str) else None
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise LocalizedValueError(Msg("backup.v.time"))
    return f"{int(m[1]):02d}:{m[2]}"


def validate_keep(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MAX_KEEP:
        raise LocalizedValueError(Msg("backup.v.keep", max=MAX_KEEP))
    return v


def validate_secrets(v: Any) -> bool:
    if not isinstance(v, bool):
        raise LocalizedValueError(Msg("backup.v.secrets"))
    return v


VALIDATORS: dict[str, Callable[[Any], Any]] = {
    "backup_enabled": validate_enabled,
    "backup_time": validate_time,
    "backup_keep": validate_keep,
    "backup_include_secrets": validate_secrets,
}


def get_config(session: Session) -> dict[str, Any]:
    out: dict[str, Any] = {}
    defaults = {"backup_enabled": DEFAULT_ENABLED, "backup_time": DEFAULT_TIME,
                "backup_keep": DEFAULT_KEEP, "backup_include_secrets": False}
    for key, setting in KEYS.items():
        raw = prof.get_setting(session, setting, defaults[key])
        try:
            out[key] = VALIDATORS[key](raw)
        except ValueError:
            out[key] = defaults[key]
    return out


# ------------------------------------------------------------------ schedule


def local_now() -> datetime:
    """Now in the container time zone (``TZ``), timezone-aware."""
    return datetime.now().astimezone()


def next_run(now: datetime, hhmm: str, enabled: bool = True) -> datetime | None:
    """The next occurrence of ``hhmm`` strictly after ``now`` (in ``now``'s time zone), or ``None``
    when the schedule is off."""
    if not enabled:
        return None
    h, m = (int(x) for x in validate_time(hhmm).split(":"))
    cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if cand <= now:
        cand = (now.replace(hour=12) + timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)
    return cand


def last_run(now: datetime, hhmm: str) -> datetime:
    """The latest occurrence of ``hhmm`` at or before ``now``."""
    nxt = next_run(now, hhmm)
    assert nxt is not None
    prev = (nxt.replace(hour=12) - timedelta(days=1)).replace(hour=nxt.hour, minute=nxt.minute)
    return prev if prev <= now else nxt - timedelta(days=1)


# ------------------------------------------------------------------ files


def backups_dir(settings: Settings) -> Path:
    return settings.config / "backups"


def _timestamp(name: str) -> datetime | None:
    match = NAME_RE.fullmatch(name)
    if match:
        with contextlib.suppress(ValueError):
            return datetime.strptime(match[1], "%Y%m%d-%H%M%S")
    return None


def _backup_part(path: Path) -> tuple[str, datetime] | None:
    kind = next((k for k, ext in KINDS.items() if path.suffix == ext), None)
    if kind and (created := _timestamp(path.stem)):
        return kind, created
    return None


def list_backups(settings: Settings) -> list[dict[str, Any]]:
    """Include standalone parts for manual recovery, newest first."""
    d = backups_dir(settings)
    found: dict[str, dict[str, Any]] = {}
    if d.is_dir():
        for p in d.iterdir():
            part = _backup_part(p)
            if not part or p.is_symlink() or not p.is_file():
                continue
            kind, created = part
            e = found.setdefault(p.stem, {
                "name": p.stem, "created": created.isoformat(), "files": {}, "size": 0,
            })
            size = p.stat().st_size
            e["files"][kind] = size
            e["size"] += size
    return sorted(found.values(), key=lambda e: e["name"], reverse=True)


def resolve_file(settings: Settings, name: str, kind: str) -> Path | None:
    """The path of one backup part, only for a well-formed name (no traversal) that exists."""
    if kind not in KINDS or _timestamp(name) is None:
        return None
    p = backups_dir(settings) / (name + KINDS[kind])
    return p if p.is_file() and not p.is_symlink() else None


def delete_backup(settings: Settings, name: str) -> bool:
    if _timestamp(name) is None:
        return False
    found = False
    for ext in KINDS.values():
        p = backups_dir(settings) / (name + ext)
        if p.is_file():
            p.unlink()
            found = True
    return found


def prune(settings: Settings, keep: int) -> list[str]:
    removed = []
    pairs = [e for e in list_backups(settings) if e["files"].keys() == KINDS.keys()]
    for e in pairs[max(1, keep):]:
        delete_backup(settings, e["name"])
        removed.append(e["name"])
    return removed


def _copy_database(src_path: Path, dest: Path) -> None:
    src = sqlite3.connect(src_path, timeout=30)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")  # a single self-contained file, no -wal/-shm
            ok = dst.execute("PRAGMA quick_check").fetchone()
            if not ok or ok[0] != "ok":
                raise BackupError(Msg("backup.db_check", result=str(ok)))
        finally:
            dst.close()
    finally:
        src.close()


# ------------------------------------------------------------------ manager


class BackupManager:
    """Runs backups (manual or scheduled) and keeps the schedule thread."""

    def __init__(
        self,
        settings: Settings,
        engine: Engine,
        notify: Callable[[str, dict[str, Any]], None] | None = None,
        now: Callable[[], datetime] = local_now,
        tick: float = TICK_S,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.notify = notify
        self._now = now
        self._tick = tick
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- state
    def is_running(self) -> bool:
        return self._lock.locked()

    def last(self, session: Session) -> dict[str, Any] | None:
        v = prof.get_setting(session, SETTING_LAST)
        return v if isinstance(v, dict) else None

    def next_run(self, session: Session) -> datetime | None:
        cfg = get_config(session)
        return next_run(self._now(), cfg["backup_time"], cfg["backup_enabled"])

    def view(self, session: Session) -> dict[str, Any]:
        nxt = self.next_run(session)
        return {
            **get_config(session),
            "defaults": {"backup_enabled": DEFAULT_ENABLED, "backup_time": DEFAULT_TIME,
                         "backup_keep": DEFAULT_KEEP},
            "backups": list_backups(self.settings),
            "last": self.last(session),
            "running": self.is_running(),
            "next_run": nxt.isoformat() if nxt else None,
            "directory": str(backups_dir(self.settings)),
        }

    # -- the backup itself
    def run(self, trigger: str = "manual") -> dict[str, Any]:
        """Make one backup. Raises ``BackupBusy`` when one is running; any other failure is
        recorded, logged and notified, then re-raised."""
        if not self._lock.acquire(blocking=False):
            raise BackupBusy()
        started = self._now()
        try:
            try:
                res = self._do(started)
            except Exception as exc:
                log.exception("backup failed")
                msg = str(exc) or exc.__class__.__name__
                self._record({"ok": False, "at": started.isoformat(), "error": msg, "trigger": trigger})
                if self.notify is not None:
                    with contextlib.suppress(Exception):
                        self.notify("backup_failed", {"error": msg, "trigger": trigger})
                raise
            self._record({"ok": True, "at": started.isoformat(), "trigger": trigger, **res})
            return res
        finally:
            self._lock.release()

    def _record(self, value: dict[str, Any]) -> None:
        try:
            with Session(self.engine) as s:
                prof.set_setting(s, SETTING_LAST, value)
        except Exception:  # noqa: BLE001
            log.exception("could not record the backup result")

    def _do(self, started: datetime) -> dict[str, Any]:
        from . import settings_io  # (settings_io imports general, which imports this module)

        d = backups_dir(self.settings)
        d.mkdir(parents=True, exist_ok=True)
        for stale in d.glob(".*.tmp"):  # leftovers of an interrupted run
            part = Path(stale.stem.removeprefix("."))
            if _backup_part(part) and not stale.is_symlink() and stale.is_file():
                with contextlib.suppress(OSError):
                    stale.unlink()
        with Session(self.engine) as s:
            cfg = get_config(s)
            doc = settings_io.export_document(s, self.settings, cfg["backup_include_secrets"])
        name = PREFIX + started.strftime("%Y%m%d-%H%M%S")
        if any((d / (name + ext)).exists() for ext in KINDS.values()):
            raise BackupError(Msg("backup.name_exists", name=name))
        tmp = {k: d / f".{name}{ext}.tmp" for k, ext in KINDS.items()}
        final = {k: d / (name + ext) for k, ext in KINDS.items()}
        try:
            for target in tmp.values():
                target.touch(mode=0o600, exist_ok=False)
            _copy_database(self.settings.db_path, tmp["db"])
            tmp["json"].write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            for t in tmp.values():
                with open(t, "rb") as f:
                    os.fsync(f.fileno())
            os.replace(tmp["db"], final["db"])
            os.replace(tmp["json"], final["json"])
        except BaseException:
            for p in (*tmp.values(), *final.values()):
                if p.exists() and p not in final.values():
                    p.unlink(missing_ok=True)
            # a half-renamed pair must not stay listed
            if final["db"].exists() and not final["json"].exists():
                final["db"].unlink(missing_ok=True)
            raise
        removed = prune(self.settings, cfg["backup_keep"])
        log.info("backup %s written (%d old removed)", name, len(removed))
        return {"name": name, "size": sum(p.stat().st_size for p in final.values()), "pruned": removed}

    # -- schedule
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="backup", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(timeout=5)
        self._thread = None

    def _loop(self) -> None:
        anchor = self._now()
        while not self._stop.is_set():
            try:
                now = self._now()
                with Session(self.engine) as s:
                    cfg = get_config(s)
                if cfg["backup_enabled"] and last_run(now, cfg["backup_time"]) > anchor:
                    with contextlib.suppress(BackupBusy, Exception):  # failures are recorded by run()
                        self.run("scheduled")
                anchor = now
            except Exception:  # noqa: BLE001
                log.exception("backup scheduler")
            self._stop.wait(self._tick)
