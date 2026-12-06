"""Export audit (DESIGN 13.9): recheck the files FlacFlow exported against the history.

For every live history file (not removed, not overwritten) the job looks at the file on disk and
compares it with the size, mtime and sha256 recorded when it was written:

* ``intact``: same size and same content;
* ``modified``: another size, another content, or no longer a regular file;
* ``missing``: the file is not there any more;
* ``outside``: the recorded path is not under an allowed export root (or leaves its base path
  through a symlink): the file is not even looked at.

Two modes: ``quick`` trusts size + mtime (the sha256 is computed only when the mtime differs, to
tell a touched file from a changed one) and ``full`` always computes the sha256.

The job only READS the exported files: it writes nothing but the audit columns of the history rows
(and the "last audit" summary). Same shape as the integrity job: one background thread, the shared
process gate bounds the concurrent file reads, cancellable, SSE progress, notification at the end.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import HistoryFile, utcnow
from ..settings import Settings
from . import history as hist
from .events import EventBus
from .export import profiles as prof
from .procgate import ProcessGate

SETTING_LAST = "audit_last"
STATES = ("intact", "modified", "missing", "outside")
PROBLEMS = ("modified", "missing", "outside")
STATE_LABELS = {"intact": "integro", "modified": "modificato", "missing": "mancante", "outside": "fuori radice"}
BATCH = 50


class AuditBusy(Exception):
    pass


@dataclass(frozen=True)
class Target:
    id: int
    base_path: str
    dest_path: str
    size: int
    mtime_ns: int
    sha256: str


def _sha256(path: Path, cancel: threading.Event) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            if cancel.is_set():
                raise InterruptedError
            h.update(chunk)
    return h.hexdigest()


def check_file(
    t: Target, roots: list[Path], mode: str, cancel: threading.Event
) -> tuple[str, str | None]:
    """``(state, detail)`` of one recorded file. Raises InterruptedError when cancelled."""
    loc = hist.old_location(t.base_path, t.dest_path, roots)
    if loc is None:
        return "outside", "Il percorso non è dentro una radice di export consentita"
    p = loc[1]
    try:
        if not os.path.lexists(t.dest_path):
            return "missing", "File non trovato"
        if Path(t.dest_path).is_symlink() or not p.is_file():
            return "modified", "Non è più un file regolare"
        st = p.stat()
    except OSError as exc:
        return "modified", f"Illeggibile: {exc.strerror or exc}"
    if st.st_size != t.size:
        return "modified", f"Dimensione diversa (registrata {t.size}, trovata {st.st_size})"
    if mode == "quick" and st.st_mtime_ns == t.mtime_ns:
        return "intact", None
    try:
        same = _sha256(p, cancel) == t.sha256
    except OSError as exc:
        return "modified", f"Illeggibile: {exc.strerror or exc}"
    if not same:
        return "modified", "Contenuto diverso (sha256)"
    return "intact", ("Data di modifica diversa, contenuto identico" if st.st_mtime_ns != t.mtime_ns else None)


@dataclass
class AuditManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    gate: ProcessGate | None = None
    on_event: Callable[[str, dict[str, Any]], None] | None = None
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _start_lock: threading.Lock = field(default_factory=threading.Lock)
    _total: int = 0
    _done: int = 0
    _counts: Counter = field(default_factory=Counter)
    _mode: str = "quick"
    _scope: dict[str, Any] = field(default_factory=dict)
    _last_emit: float = 0.0
    _active: bool = False

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = ProcessGate(self.settings.max_encoders)

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        return self._active

    def progress(self) -> dict[str, Any]:
        with self._lock:
            out: dict[str, Any] = {
                "running": self.is_running(), "done": self._done, "total": self._total,
                "counts": dict(self._counts), "mode": self._mode, "scope": dict(self._scope),
            }
        with Session(self.engine) as s:
            out["last"] = prof.get_setting(s, SETTING_LAST)
        return out

    # -------------------------------------------------------------- control

    def start(
        self, mode: str = "quick", run_id: int | None = None, album_folder_rel: str | None = None
    ) -> int:
        """Start the job over the live history files (all, one run, or one source album). Returns
        the number of files to check (0: nothing started)."""
        if mode not in ("quick", "full"):
            raise ValueError("modalità non valida")
        with self._start_lock:
            if self.is_running():
                raise AuditBusy("Una verifica export è già in corso.")
            q = select(
                HistoryFile.id, HistoryFile.base_path, HistoryFile.dest_path, HistoryFile.size,
                HistoryFile.mtime_ns, HistoryFile.sha256,
            ).where(col(HistoryFile.removed_at).is_(None))
            if run_id is not None:
                q = q.where(HistoryFile.run_id == run_id)
            if album_folder_rel is not None:
                q = q.where(HistoryFile.album_folder_rel == album_folder_rel)
            with Session(self.engine) as s:
                targets = [Target(*r) for r in s.exec(q.order_by(col(HistoryFile.id))).all()]
            if not targets:
                return 0
            self._cancel = threading.Event()
            with self._lock:
                self._total, self._done, self._counts, self._mode = len(targets), 0, Counter(), mode
                self._scope = {"run_id": run_id, "album_folder_rel": album_folder_rel}
                self._active = True
            self._thread = threading.Thread(
                target=self._run, args=(targets, mode, self._cancel), name="export-audit", daemon=True
            )
            self._thread.start()
        self.bus.publish("audit.started", {"total": len(targets)})
        self._emit(force=True)
        return len(targets)

    def cancel(self, wait: bool = False) -> bool:
        running = self.is_running()
        self._cancel.set()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=15)
        return running

    shutdown = cancel

    # -------------------------------------------------------------- internals

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("audit.progress", self.progress())

    def _one(self, t: Target, mode: str, cancel: threading.Event) -> tuple[Target, str, str | None] | None:
        assert self.gate is not None
        with self.gate.slot(cancel) as got:
            if not got or cancel.is_set():
                return None
            try:
                state, detail = check_file(t, self.settings.allowed_roots, mode, cancel)
            except InterruptedError:
                return None
            except Exception as exc:  # noqa: BLE001 - one odd file must not stop the audit
                state, detail = "modified", f"Controllo non riuscito: {type(exc).__name__}: {exc}"
        return t, state, detail

    def _store(self, batch: list[tuple[Target, str, str | None]]) -> None:
        now = utcnow()
        with Session(self.engine) as s:
            for t, state, detail in batch:
                row = s.get(HistoryFile, t.id)
                if row is None:  # forgotten meanwhile
                    continue
                row.audit_state, row.audit_at, row.audit_detail = state, now, detail
                s.add(row)
            s.commit()

    def _run(self, targets: list[Target], mode: str, cancel: threading.Event) -> None:
        batch: list[tuple[Target, str, str | None]] = []
        error: str | None = None
        try:
            n = max(1, self.settings.max_encoders)
            with ThreadPoolExecutor(max_workers=n) as pool:
                for res in pool.map(lambda t: self._one(t, mode, cancel), targets):
                    if res is None:
                        continue
                    batch.append(res)
                    with self._lock:
                        self._counts[res[1]] += 1
                        self._done += 1
                    if len(batch) >= BATCH:
                        self._store(batch)
                        batch = []
                    self._emit()
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"
        finally:
            if batch:
                self._store(batch)
            cancelled = cancel.is_set()
            with self._lock:
                counts = dict(self._counts)
                done, total, scope = self._done, self._total, dict(self._scope)
            summary = {
                "at": hist.iso(utcnow()), "mode": mode, "scope": scope, "total": total,
                "checked": done, "counts": counts, "cancelled": cancelled, "error": error,
            }
            with Session(self.engine) as s:
                prof.set_setting(s, SETTING_LAST, summary)
            with self._lock:
                self._active = False
            self._emit(force=True)
            self.bus.publish("audit.finished", {"cancelled": cancelled})
            problems = sum(counts.get(k, 0) for k in PROBLEMS)
            if problems and not cancelled and self.on_event is not None:
                with contextlib.suppress(Exception):  # a notification never disturbs the audit
                    self.on_event("audit_problems", {
                        **{k: counts.get(k, 0) for k in PROBLEMS}, "checked": done, "mode": mode,
                    })
