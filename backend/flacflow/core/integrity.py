"""Integrity check of the source FLAC files (DESIGN 12.1).

``flac -t`` decodes the whole file and compares the audio with the MD5 stored in STREAMINFO.
Results are cached on the track row, keyed by the source size/mtime. The job never modifies a
source file and never holds ``MUTATION_LOCK`` while decoding (only for the short DB writes).
"""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mutagen.flac import FLAC
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Track, Workspace, utcnow
from ..i18n import Msg, raw
from ..settings import Settings
from . import lossy as L
from . import overlay, sources
from .events import EventBus
from .export.mp3_encoder import ProcessRegistry
from .paths import UnsafePathError
from .procgate import ProcessGate

FINAL = ("ok", "corrupt", "unverifiable", "error")
PROBLEMS = ("corrupt", "unverifiable", "error")
UNVERIFIABLE_MSG = Msg("integrity.unverifiable")
_OPEN_FAILURES = ("can't open", "cannot open", "no such file", "permission denied", "not a regular")


@dataclass
class CheckResult:
    status: str  # ok | corrupt | unverifiable | error
    message: Any = None


def effective_status(t: Track) -> str:
    """The cached status, unless it was computed for a different size/mtime than the loaded one."""
    if t.integrity_status in FINAL and (
        t.integrity_size != t.size or t.integrity_mtime_ns != t.mtime_ns
    ):
        return "pending"
    return t.integrity_status


_NOISE = re.compile(r"(?i)bug report|github\.com|monitor.*feature|metaflac --show|more advanced encoder|may be corrupted|^not able to decode|^version number")
_SIGNAL = re.compile(r"(?i)error|mismatch|state =|\*\*\*|warning")


def _tail(text: str, name: str = "", limit: int = 300) -> str:
    """The informative lines of a ``flac`` error output (file name and boilerplate removed)."""
    lines: list[str] = []
    for row in text.replace("\r", "\n").split("\n"):
        ln = row.strip()
        if name and ln.startswith(name + ":"):
            ln = ln[len(name) + 1 :].strip()
        ln = re.sub(r"^\*\*\* Got error code \d+:", "", ln).strip()
        if ln and _SIGNAL.search(ln) and not _NOISE.search(ln) and ln not in lines:
            lines.append(ln)
    if not lines:
        lines = [x.strip() for x in text.splitlines() if x.strip() and not _NOISE.search(x)][-3:]
    return " | ".join(lines)[:limit]


def _kill_if_cancelled(proc: subprocess.Popen, cancel: threading.Event | None) -> None:
    """Close the window between ``Popen`` and ``registry.add``: a cancel (``cancel.set()`` then
    ``registry.kill_all()``) that ran in between never saw this process, so it would run to its end."""
    if cancel is not None and cancel.is_set():
        with contextlib.suppress(OSError):
            proc.kill()


def run_flac_test(
    path: Path, registry: ProcessRegistry | None = None, cancel: threading.Event | None = None
) -> CheckResult:
    """``flac -t -s`` on ``path``; raises ``InterruptedError`` when cancelled."""
    exe = shutil.which("flac")
    if exe is None:
        return CheckResult("error", Msg("integrity.flac_missing"))
    try:
        proc = subprocess.Popen(
            [exe, "--test", "--silent", "--", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return CheckResult("error", Msg("integrity.start_failed", error=str(exc)))
    if registry is not None:
        registry.add(proc)
    _kill_if_cancelled(proc, cancel)
    try:
        err = proc.communicate()[1].decode(errors="replace")
    finally:
        if registry is not None:
            registry.remove(proc)
    if cancel is not None and cancel.is_set():
        raise InterruptedError
    if proc.returncode != 0:
        if proc.returncode < 0:  # killed by a signal that was not our cancel
            return CheckResult("error", Msg("integrity.signal", sig=-proc.returncode))
        tail = _tail(err, path.name)
        msg = raw(tail) if tail else Msg("integrity.returned", rc=proc.returncode)
        if any(m in err.lower() for m in _OPEN_FAILURES):
            return CheckResult("error", msg)
        return CheckResult("corrupt", msg)
    try:
        md5 = int(FLAC(path).info.md5_signature or 0)
    except Exception as exc:  # noqa: BLE001 - decodable by flac but not parseable
        return CheckResult("error", Msg("integrity.metadata", error=str(exc)))
    if md5 == 0:
        return CheckResult("unverifiable", UNVERIFIABLE_MSG)
    return CheckResult("ok")


def run_original_test(
    path: Path, fmt: str, registry: ProcessRegistry | None = None, cancel: threading.Event | None = None
) -> CheckResult | None:
    """A converted source (DESIGN 17.2): the original must decode completely
    (``ffmpeg -v error -i src -f null -``). None when it does."""
    exe = shutil.which("ffmpeg")
    if exe is None:
        return CheckResult("error", Msg("encode.tool_missing", tool="ffmpeg"))
    if not path.is_file():
        return CheckResult("error", Msg("plan.source_missing"))
    try:
        proc = subprocess.Popen(
            [exe, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return CheckResult("error", Msg("integrity.start_failed", error=str(exc)))
    if registry is not None:
        registry.add(proc)
    _kill_if_cancelled(proc, cancel)
    try:
        err = proc.communicate()[1].decode(errors="replace").strip()
    finally:
        if registry is not None:
            registry.remove(proc)
    if cancel is not None and cancel.is_set():
        raise InterruptedError
    if proc.returncode != 0 or err:
        return CheckResult("corrupt", Msg("integrity.original_failed", fmt=fmt, error=err[-300:] or f"rc={proc.returncode}"))
    return None


@dataclass
class IntegrityManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    gate: ProcessGate | None = None
    registry: ProcessRegistry = field(default_factory=ProcessRegistry)
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _queue: deque[int] = field(default_factory=deque)
    _queued: set[int] = field(default_factory=set)
    _total: int = 0
    _done: int = 0
    _last_emit: float = 0.0
    on_event: Callable[[str, dict[str, Any]], None] | None = None  # notification hook

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = ProcessGate(self.settings.max_encoders)

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        return self._thread is not None

    def progress(self) -> dict[str, Any]:
        with self._lock:
            return {"running": self.is_running(), "done": self._done, "total": self._total}

    # -------------------------------------------------------------- control

    def enqueue(self, track_ids: list[int], force: bool = False) -> int:
        """Queue tracks for a check; returns how many will actually be (re)checked.

        Tracks with a valid cached result (same size/mtime on disk) are skipped unless ``force``.
        """
        todo: list[int] = []
        with Session(self.engine) as s:
            tracks = s.exec(select(Track).where(col(Track.id).in_(track_ids or [-1]))).all()
            for t in tracks:
                if not force and self._cached_valid(t):
                    continue
                todo.append(t.id)  # type: ignore[arg-type]
        if not todo:
            return 0
        with self._lock:
            new = [i for i in todo if i not in self._queued]
            if not new:
                return 0
            self._queue.extend(new)
            self._queued.update(new)
            self._total += len(new)
            # a cancelled job is still winding down: start a fresh one for the new entries
            if self._thread is None or self._cancel.is_set():
                self._cancel = threading.Event()
                self._total, self._done = len(new), 0
                self._thread = threading.Thread(
                    target=self._run, args=(self._cancel,), name="integrity", daemon=True
                )
                self._thread.start()
        self._set_status(new, "pending")
        self.bus.publish("integrity.changed", {"ids": new})
        self._emit(force=True)
        return len(new)

    def enqueue_workspace(self, force: bool = False) -> int:
        with Session(self.engine) as s:
            ids = [i for i in s.exec(select(Track.id)).all() if i is not None]
        return self.enqueue(ids, force)

    def cancel(self, wait: bool = True) -> None:
        self._cancel.set()
        self.registry.kill_all()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=15)

    shutdown = cancel

    # -------------------------------------------------------------- internals

    def _stat(self, rel: str) -> tuple[Path, int, int] | None:
        try:
            p = sources.resolve_source(self.settings, rel)
            st = p.stat()
        except (OSError, UnsafePathError):
            return None
        return p, st.st_size, st.st_mtime_ns

    def _cached_valid(self, t: Track) -> bool:
        if t.integrity_status not in FINAL:
            return False
        st = self._stat(t.rel_path)
        return (
            st is not None
            and st[1] == t.integrity_size
            and st[2] == t.integrity_mtime_ns
        )

    def _set_status(self, ids: list[int], status: str) -> None:
        if not ids:
            return
        with overlay.MUTATION_LOCK, Session(self.engine) as s:
            for t in s.exec(select(Track).where(col(Track.id).in_(ids))).all():
                # a known verdict stays in force while the track is rechecked: a forced re-run
                # must never turn "corrupt" into "not yet checked" for the export planner
                if t.integrity_status in FINAL:
                    continue
                t.integrity_status = status
                t.integrity_message = None
                s.add(t)
            s.commit()

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("integrity.progress", self.progress())

    def _pop(self) -> int | None:
        with self._lock:
            if not self._queue:
                return None
            tid = self._queue.popleft()
            self._queued.discard(tid)
            return tid

    def _run(self, cancel: threading.Event) -> None:
        n = max(1, self.settings.max_encoders)
        try:
            while True:
                with ThreadPoolExecutor(max_workers=n) as pool:
                    for f in [pool.submit(self._worker, cancel) for _ in range(n)]:
                        f.result()
                with self._lock:
                    # entries queued while the last workers were leaving: go round again
                    if not self._queue or cancel.is_set():
                        # one critical section with the emptiness check: an enqueue can no
                        # longer see a thread that is about to leave and skip starting a new one
                        if not cancel.is_set():  # (a cancel is wrapped up in ``finally``)
                            self._thread = None
                        break
        finally:
            with self._lock:
                mine = self._thread is threading.current_thread()
                pending = list(self._queue) if cancel.is_set() and mine else []
                # (unless a newer job already took over the queue)
                if cancel.is_set() and self._thread is threading.current_thread():
                    self._queue.clear()
                    self._queued.clear()
            if pending:
                self._set_status(pending, "pending")
            self._reset_unfinished(cancel)
            self._emit(force=True)
            self.bus.publish("integrity.finished", {"cancelled": cancel.is_set()})
            if not cancel.is_set():
                self._notify_problems()
            # only now the job counts as finished: is_running() must not turn false while killed
            # tracks are still marked "running" (seen as a race on slow CI runners)
            with self._lock:
                if self._thread is threading.current_thread():
                    self._thread = None

    def _notify_problems(self) -> None:
        """Tell the notification targets when the finished pass left corrupt files behind."""
        if self.on_event is None:
            return
        try:
            with Session(self.engine) as s:
                ws = s.exec(select(Workspace).order_by(col(Workspace.id))).first()
                if ws is None:
                    return
                tracks = s.exec(select(Track).where(Track.workspace_id == ws.id)).all()
                st = [effective_status(t) for t in tracks]
                corrupt, error = st.count("corrupt"), st.count("error")
                if not (corrupt or error):
                    return
                data = {"corrupt": corrupt, "error": error, "workspace": ws.name}
            self.on_event("integrity_problems", data)
        except Exception:  # noqa: BLE001
            pass

    def _reset_unfinished(self, cancel: threading.Event) -> None:
        if not cancel.is_set():
            return
        with overlay.MUTATION_LOCK, Session(self.engine) as s:
            for t in s.exec(select(Track).where(Track.integrity_status == "running")).all():
                t.integrity_status = "pending"
                s.add(t)
            s.commit()

    def _worker(self, cancel: threading.Event) -> None:
        while not cancel.is_set():
            tid = self._pop()
            if tid is None:
                # a late enqueue may have raced with the last worker leaving: loop ends only when empty
                return
            try:
                self._check_one(tid, cancel)
            except InterruptedError:
                return
            except Exception as exc:  # noqa: BLE001 - never kill the pool over one track
                self._store(tid, CheckResult("error", f"{type(exc).__name__}: {exc}"), None)
            with self._lock:
                self._done += 1
            self._emit()

    def _check_one(self, tid: int, cancel: threading.Event) -> None:
        with Session(self.engine) as s:
            t = s.get(Track, tid)
            if t is None:
                return
            rel, src_fmt = t.rel_path, t.src_format
            lossy_label = (
                L.format_label(t.codec, None) if t.lossy else None  # "MP3" / "AAC" / "Opus" / "Vorbis"
            )
        st = self._stat(rel)
        if st is None:
            self._store(tid, CheckResult("error", Msg("plan.source_missing")), None)
            return
        path, size, mtime = st
        self._set_status([tid], "running")
        self.bus.publish("integrity.changed", {"ids": [tid]})
        assert self.gate is not None
        with self.gate.slot(cancel) as got:
            if not got:
                raise InterruptedError
            if lossy_label is not None:  # a lossy source has no MD5: a complete decode without errors is the check
                res = run_original_test(path, lossy_label, self.registry, cancel) or CheckResult("ok")
            else:
                res = run_flac_test(path, self.registry, cancel)
            if src_fmt and res.status in ("ok", "unverifiable"):  # both the FLAC and the original
                try:
                    original = sources.resolve_original(self.settings, rel)
                except UnsafePathError:
                    original = Path(rel)
                bad = run_original_test(original, src_fmt, self.registry, cancel)
                if bad is not None:
                    res = bad
        self._store(tid, res, (size, mtime))

    def _store(self, tid: int, res: CheckResult, stat: tuple[int, int] | None) -> None:
        with overlay.MUTATION_LOCK, Session(self.engine) as s:
            t = s.get(Track, tid)
            if t is None:
                return
            t.integrity_status = res.status
            t.integrity_message = res.message
            t.integrity_size, t.integrity_mtime_ns = stat if stat else (None, None)
            t.integrity_checked_at = utcnow()
            s.add(t)
            s.commit()
        self.bus.publish("integrity.changed", {"ids": [tid]})


def album_integrity(tracks: list[Track]) -> dict[str, int]:
    out = {"total": len(tracks), "ok": 0, "corrupt": 0, "unverifiable": 0, "error": 0,
           "pending": 0, "running": 0}
    for t in tracks:
        out[effective_status(t)] += 1
    return out


def view(t: Track) -> dict[str, Any]:
    return {
        "status": effective_status(t),
        "message": t.integrity_message,
        "checked_at": t.integrity_checked_at.isoformat() if t.integrity_checked_at else None,
    }
