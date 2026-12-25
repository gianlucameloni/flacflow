"""Reconnect to read-only work. The first synchronous route keeps running on disconnect."""

import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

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
    expires: float = float("inf")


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

    def __init__(self, changed: Callable = lambda: None) -> None:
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
            entries = [e for e in self._entries.values() if e.expires > time.monotonic()
                       and e.info.get("workspace") == workspace]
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
        while True:
            with self._lock:
                now = time.monotonic()
                self._entries = {k: v for k, v in self._entries.items() if v.expires > now}
                entry = self._entries.get(key)
                if entry is None:
                    entry = self._entries[key] = _Entry(info=info or {})
                    break
            # Never hold the registry lock across disk I/O or a wait for another request.
            if not entry.result.done() or all(_stamp(p) == s for p, s in entry.files.items()):
                return entry.result.result(), True
            with self._lock:
                if self._entries.get(key) is entry:
                    del self._entries[key]

        self.changed()
        current = _current.set(entry)
        token = _watched.set(entry.files)
        try:
            view = compute()
            if entry.stop.is_set():
                raise Stopped
        except BaseException as exc:
            with self._lock:
                del self._entries[key]
            self.changed()
            entry.result.set_exception(exc)
            raise
        finally:
            _current.reset(current)
            _watched.reset(token)
        with self._lock:
            entry.expires = time.monotonic() + 900
            entry.result.set_result(view)
            finished = [k for k, v in self._entries.items() if v.result.done()]
            for old in finished[:-6]:
                del self._entries[old]
        self.changed()
        return view, False
