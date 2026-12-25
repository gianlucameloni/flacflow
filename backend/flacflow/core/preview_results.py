"""Reconnect to read-only work. The first synchronous route keeps running on disconnect."""

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from .review_store import ReviewStore

log = logging.getLogger(__name__)
View = dict[str, Any]
Stamp = tuple[int, ...] | None
_watched = ContextVar[dict[Path, Stamp] | None]("preview_files", default=None)


def _stamp(path: Path) -> Stamp:
    try:
        st = path.lstat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    except OSError:
        return None


def watch(path: Path) -> None:
    files = _watched.get()
    if files is not None and path not in files:
        files[path] = _stamp(path)


@dataclass
class _Entry:
    id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=time.time)
    info: dict = field(default_factory=dict)
    stop: threading.Event = field(default_factory=threading.Event)
    done: int = 0
    total: int = 0
    result: Future[View] = field(default_factory=Future)
    files: dict[Path, Stamp] = field(default_factory=dict)


class Stopped(Exception):
    pass


_current = ContextVar[_Entry | None]("export_progress", default=None)


def advance(done: int, total: int) -> None:
    if entry := _current.get():
        if entry.stop.is_set():
            raise Stopped
        entry.done, entry.total = done, total


class PreviewResults:
    """Share only finished views or a pending result, never a request's SQL session."""

    def __init__(self, store: ReviewStore, changed: Callable = lambda: None) -> None:
        self.store = store
        self.changed = changed
        self._lock = threading.Lock()
        self._entries: dict[tuple, _Entry] = {}

    def cancel(self, workspace: int | None, key: str) -> bool:
        with self._lock:
            for e in self._entries.values():
                if (e.id == key and e.info.get("kind") == "export"
                        and e.info.get("workspace") == workspace and not e.result.done()):
                    e.stop.set()
                    return True
        return False

    def recent(self, workspace: int, cleanup, details: bool = False) -> list[dict]:
        with self._lock:
            entries = [e for e in self._entries.values() if e.info.get("workspace") == workspace
                       and e.info.get("kind") != "archive"]
        jobs = []
        for entry in entries:
            info = entry.info if details else {k: v for k, v in entry.info.items() if k != "inputs"}
            progress = {}
            if info["kind"] == "cleanup":
                progress = cleanup.status(info["run"], info["key"]) or {}
            jobs.append({**info, "id": entry.id, "started": entry.started,
                         "status": "done" if entry.result.done() else "running",
                         "done": entry.done, "total": entry.total, **progress})
        return jobs

    def get(self, key: tuple, compute: Callable[[], View], info: dict | None = None) -> tuple[View, bool]:
        with self._lock:
            pending = self._entries.get(key)
            if pending is None:
                entry = self._entries[key] = _Entry(info=info or {})
        if pending is not None:
            return pending.result.result(), True

        # A digest keeps settings and request parameters out of the lookup key on disk.
        identity = hashlib.sha256(repr(key).encode()).hexdigest()
        reused = False
        try:
            saved = self.store.preview(identity)
            if saved:
                if all(_stamp(Path(p)) == (tuple(stamp) if stamp else None)
                       for p, stamp in saved["files"].items()):
                    reused = True
                    entry.result.set_result(saved["view"])
                    return saved["view"], True
                self.store.discard(saved["id"])

            self.changed()
            current = _current.set(entry)
            token = _watched.set(entry.files)
            try:
                view = compute()
                if entry.stop.is_set():
                    raise Stopped
            finally:
                _current.reset(current)
                _watched.reset(token)

            summary = {k: v for k, v in entry.info.items() if k != "inputs"}
            summary.setdefault("workspace", None)
            summary.update(id=entry.id, started=entry.started, status="done", done=entry.done, total=entry.total)
            context = {"inputs": entry.info["inputs"]} if "inputs" in entry.info else {}
            try:
                self.store.save(summary, context, identity=identity, payload={
                    "view": view, "files": {str(p): stamp for p, stamp in entry.files.items()},
                })
            except Exception:
                log.exception("Could not save preview")
            entry.result.set_result(view)
            return view, False
        except BaseException as exc:
            entry.result.set_exception(exc)
            raise
        finally:
            with self._lock:
                del self._entries[key]
            if not reused:
                self.changed()
