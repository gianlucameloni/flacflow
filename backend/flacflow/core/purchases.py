"""New purchases (DESIGN 13.6): a cheap periodic look at the first two levels of the source.

The poller lists ``/source`` and its first-level folders (never deeper than two levels), and
remembers in the database what it has seen, so a restart announces nothing twice. A candidate is
a folder or a ``.zip``; it counts as a purchase when it holds FLAC files, was not exported before
(history) and has not been touched for a few seconds (a copy in progress is announced when it is
over). The source is only ever read.

Level one folders that do not hold FLACs themselves are containers (``Acquisti``, ``Bandcamp``):
their own folders and ZIPs are the candidates. Containers and empty candidates are remembered with
their modification time and looked at again only when it changes (or on an explicit check).
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import SeenPurchase, Workspace, utcnow
from ..settings import Settings
from . import general, history, zipimport
from .events import EventBus
from .export import profiles as prof
from .paths import join_zip_rel, to_rel
from .scan import disc_number, natural_key

log = logging.getLogger("flacflow.purchases")

SETTING_INTERVAL = "purchases_interval_min"
SETTING_BASELINE = "purchases_baseline_done"
DEFAULT_INTERVAL_MIN = 5
MAX_INTERVAL_MIN = 24 * 60
SETTLE_SECONDS = 30  # a candidate touched more recently than this is probably still being copied
WALK_LIMIT = 5000  # entries looked at per candidate
MAX_ALBUMS = 300  # album folders remembered per item

NEW, IGNORED, EXPORTED, PENDING, CONTAINER = "new", "ignored", "exported", "pending", "container"


def get_interval(session: Session) -> int:
    v = prof.get_setting(session, SETTING_INTERVAL, DEFAULT_INTERVAL_MIN)
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_INTERVAL_MIN else DEFAULT_INTERVAL_MIN


def validate_interval(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_INTERVAL_MIN:
        raise ValueError(f"intervallo non valido: indica i minuti (0 = spento, massimo {MAX_INTERVAL_MIN})")
    return v


@dataclass
class Candidate:
    kind: str  # folder | zip
    path: str  # relative to the source
    size: int = 0
    mtime_ns: int = 0
    flac_count: int = 0
    albums: list[str] = field(default_factory=list)
    settled: bool = True
    has_direct: bool = False  # the folder itself is an album (holds FLACs / disc folders)


@dataclass
class ScanResult:
    found: list[str] = field(default_factory=list)  # paths newly announced
    checked: int = 0
    at: float = 0.0


def _is_dir(e: os.DirEntry[str]) -> bool:
    try:
        return e.is_dir(follow_symlinks=True)
    except OSError:
        return False


def _walk(root: Path, source: Path, disc_re: re.Pattern[str]) -> Candidate:
    """Bounded look at a folder: FLAC count, size and album folders (relative to the source)."""
    cand = Candidate("folder", to_rel(source, root))
    src = source.resolve()
    newest = 0
    seen = 0
    dirs: set[str] = set()
    with contextlib.suppress(OSError):
        newest = root.stat().st_mtime_ns
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        here = 0
        for name in filenames:
            seen += 1
            if name.startswith("."):
                continue
            if name.lower().endswith(".flac"):
                here += 1
                try:
                    st = os.stat(os.path.join(dirpath, name))
                except OSError:
                    continue
                cand.size += st.st_size
                newest = max(newest, st.st_mtime_ns)
        cand.flac_count += here
        with contextlib.suppress(OSError):
            newest = max(newest, os.stat(dirpath).st_mtime_ns)
        if here:
            d = Path(dirpath)
            if d != root and disc_number(d.name, disc_re) is not None:
                d = d.parent
            if d == root:
                cand.has_direct = True
            dirs.add(d.resolve().relative_to(src).as_posix() if d.resolve() != src else "")
        if seen >= WALK_LIMIT:
            break
    cand.mtime_ns = newest
    cand.albums = sorted(dirs)[:MAX_ALBUMS]
    return cand


def _zip_candidate(p: Path, source: Path, disc_re: re.Pattern[str]) -> Candidate:
    rel = to_rel(source, p)
    st = p.stat()
    cand = Candidate("zip", rel, size=st.st_size, mtime_ns=st.st_mtime_ns)
    try:
        info = zipimport.browse_info(p, disc_re)
    except zipimport.ZipImportError:
        return cand  # unreadable (or still being written): no FLACs yet
    cand.flac_count = int(info["flac_count"])  # type: ignore[call-overload]
    cand.size = max(cand.size, int(info["size"]))  # type: ignore[call-overload]
    cand.albums = sorted(join_zip_rel(rel, d) for d in info["album_dirs"])[:MAX_ALBUMS]  # type: ignore[attr-defined]
    return cand


@dataclass
class PurchaseWatcher:
    settings: Settings
    engine: Engine
    bus: EventBus
    notify: Callable[[str, dict[str, Any]], None] | None = None
    settle_seconds: float = SETTLE_SECONDS
    _thread: threading.Thread | None = None
    _stop: threading.Event = field(default_factory=threading.Event)
    _wake: threading.Event = field(default_factory=threading.Event)
    _scan_lock: threading.Lock = field(default_factory=threading.Lock)
    last_check: float | None = None
    last_error: str | None = None

    # -------------------------------------------------------------- lifecycle

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="purchases", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None:
            t.join(timeout=5)
        self._thread = None

    def poke(self) -> None:
        """The interval changed: re-read it now."""
        self._wake.set()

    def _loop(self) -> None:
        first = True
        while not self._stop.is_set():
            minutes = DEFAULT_INTERVAL_MIN
            try:
                with Session(self.engine) as s:
                    minutes = get_interval(s)
                if minutes > 0:
                    # the very first scan of an installation is a baseline: what is already in the
                    # source is not "new"
                    self.scan(baseline=first and self._needs_baseline())
                    first = False
            except Exception as exc:  # noqa: BLE001 - the poller must survive anything
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("controllo nuovi acquisti non riuscito")
            self._wake.clear()
            if self._stop.is_set():  # (checked after the clear: a stop() in between is not lost)
                break
            wait = minutes * 60 if minutes > 0 else 3600
            self._wake.wait(wait)

    def _needs_baseline(self) -> bool:
        with Session(self.engine) as s:
            return not prof.get_setting(s, SETTING_BASELINE, False)

    # -------------------------------------------------------------- scan

    def scan(self, force: bool = False, baseline: bool = False) -> ScanResult:
        """One pass over the source; ``force`` re-examines empty candidates and containers,
        ``baseline`` records what it finds as already known (no announcement)."""
        with self._scan_lock:
            return self._scan(force, baseline)

    def _scan(self, force: bool, baseline: bool) -> ScanResult:
        source = self.settings.source
        res = ScanResult(at=time.time())
        if not source.is_dir():
            self.last_error = "La cartella sorgente non esiste"
            return res
        self.last_error = None
        src = source.resolve()
        with Session(self.engine) as s:
            disc_re = re.compile(general.get_disc_regex(s, self.settings), re.IGNORECASE)
            matcher = history.FolderMatcher(history.exported_folders(s))
            rows = {r.path: r for r in s.exec(select(SeenPurchase)).all()}
            alive: set[str] = set()
            fresh: list[SeenPurchase] = []

            def entries(p: Path) -> list[os.DirEntry[str]]:
                try:
                    out = [
                        e for e in os.scandir(p)
                        if not e.name.startswith(".") and (
                            _is_dir(e) or (e.name.lower().endswith(".zip") and e.is_file(follow_symlinks=True))
                        )
                    ]
                except OSError:
                    return []
                return sorted(out, key=lambda e: natural_key(e.name))

            def inside_source(p: Path) -> bool:
                try:
                    return p.resolve().is_relative_to(src)
                except OSError:
                    return False

            def settled(c: Candidate) -> bool:
                return (time.time_ns() - c.mtime_ns) / 1e9 >= self.settle_seconds

            def evaluate(e: os.DirEntry[str], level: int) -> None:
                p = Path(e.path)
                if not inside_source(p):
                    return
                rel = to_rel(src, p)
                alive.add(rel)
                row = rows.get(rel)
                is_zip = not _is_dir(e)
                try:
                    mt = p.stat().st_mtime_ns
                except OSError:
                    return
                if row is not None and row.status in (NEW, IGNORED, EXPORTED):
                    return
                if row is not None and row.status in (PENDING, CONTAINER) and not force and row.mtime_ns == mt:
                    if row.status == CONTAINER:
                        for c in entries(p):
                            evaluate(c, 2)
                    return
                res.checked += 1
                cand = _zip_candidate(p, src, disc_re) if is_zip else _walk(p, src, disc_re)
                if not cand.flac_count:
                    _remember(rel, PENDING, cand, mt)
                    return
                if level == 1 and not is_zip and not cand.has_direct:
                    _remember(rel, CONTAINER, cand, mt)  # holds albums, is not one
                    for c in entries(p):
                        evaluate(c, 2)
                    return
                if not baseline and not settled(cand):
                    return  # being copied: look again at the next pass
                exported = bool(cand.albums) and all(
                    matcher.match(a) is not None for a in cand.albums
                )
                _remember(rel, EXPORTED if exported else (IGNORED if baseline else NEW), cand, mt)
                if not exported and not baseline:
                    res.found.append(rel)

            def _remember(rel: str, status: str, cand: Candidate, mt: int) -> None:
                row = rows.get(rel)
                if row is None:
                    row = SeenPurchase(path=rel, first_seen=utcnow())
                    rows[rel] = row
                    fresh.append(row)
                row.kind = cand.kind
                row.status = status
                row.size = cand.size
                row.mtime_ns = mt
                row.flac_count = cand.flac_count
                row.albums = cand.albums
                s.add(row)

            for e in entries(src):
                evaluate(e, 1)
            for rel, row in list(rows.items()):  # gone from the source: forget it
                if rel not in alive:
                    s.delete(row)
            if baseline:
                prof.set_setting(s, SETTING_BASELINE, True)
            s.commit()
        self.last_check = time.time()
        if res.found:
            self.bus.publish("purchases.changed", {"found": len(res.found)})
            if self.notify is not None:
                self.notify("purchases_new", {"count": len(res.found), "names": [_name(p) for p in res.found]})
        return res

    # -------------------------------------------------------------- queries / actions

    def items(self, session: Session) -> list[dict[str, Any]]:
        """New purchases, newest first: not ignored, not exported (history re-checked now), not
        the open workspace, still present."""
        ws = session.exec(select(Workspace).order_by(col(Workspace.id))).first()
        matcher = history.FolderMatcher(history.exported_folders(session))
        out: list[tuple[datetime, dict[str, Any]]] = []
        for r in session.exec(select(SeenPurchase).where(SeenPurchase.status == NEW)).all():
            if ws is not None and ws.root_rel == r.path:
                continue
            if r.albums and all(matcher.match(a) is not None for a in r.albums):
                continue
            if not (self.settings.source / r.path).exists():
                continue
            out.append((_aware(r.first_seen), {
                "id": r.id,
                "path": r.path,
                "name": _name(r.path),
                "kind": r.kind,
                "size": r.size,
                "flac_count": r.flac_count,
                "found_at": _aware(r.first_seen).isoformat(),
            }))
        out.sort(key=lambda x: x[0], reverse=True)
        return [d for _, d in out]

    def ignore(self, session: Session, paths: list[str] | None) -> int:
        """Ignore the given items (``None`` = every new one)."""
        n = 0
        for r in session.exec(select(SeenPurchase).where(SeenPurchase.status == NEW)).all():
            if paths is None or r.path in paths:
                r.status = IGNORED
                session.add(r)
                n += 1
        session.commit()
        if n:
            self.bus.publish("purchases.changed", {})
        return n

    def view(self, session: Session) -> dict[str, Any]:
        items = self.items(session)
        return {
            "items": items,
            "count": len(items),
            "interval_min": get_interval(session),
            "last_check": datetime.fromtimestamp(self.last_check, UTC).isoformat() if self.last_check else None,
            "error": self.last_error,
        }


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _name(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1]
