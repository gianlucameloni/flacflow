"""Reconnect to read-only work. The first synchronous route keeps running on disconnect."""

import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
    result: Future[View] = field(default_factory=Future)
    files: dict[Path, Stamp] = field(default_factory=dict)
    expires: float = float("inf")


class PreviewResults:
    """Share only finished views or a pending result, never a request's SQL session."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[tuple, _Entry] = {}

    def get(self, key: tuple, compute: Callable[[], View]) -> tuple[View, bool]:
        while True:
            with self._lock:
                now = time.monotonic()
                self._entries = {k: v for k, v in self._entries.items() if v.expires > now}
                entry = self._entries.get(key)
                if entry is None:
                    entry = self._entries[key] = _Entry()
                    break
            # Never hold the registry lock across disk I/O or a wait for another request.
            if not entry.result.done() or all(_stamp(p) == s for p, s in entry.files.items()):
                return entry.result.result(), True
            with self._lock:
                if self._entries.get(key) is entry:
                    del self._entries[key]

        token = _watched.set(entry.files)
        try:
            view = compute()
        except BaseException as exc:
            with self._lock:
                del self._entries[key]
            entry.result.set_exception(exc)
            raise
        finally:
            _watched.reset(token)
        with self._lock:
            entry.expires = time.monotonic() + 900
            entry.result.set_result(view)
            finished = [k for k, v in self._entries.items() if v.result.done()]
            for old in finished[:-6]:
                del self._entries[old]
        return view, False
