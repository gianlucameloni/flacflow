"""New purchases (DESIGN 13.6, 14.6): a cheap periodic look at the first two levels of the source.

The poller lists ``/source`` and its first-level folders (never deeper than two levels). A
candidate is a folder or a ``.zip``; it is a purchase when it holds FLAC files and has not been
touched for a few seconds (a copy in progress is announced when it is over). Regular scans compare source
identities with local decisions. Export history is checked only on explicit request.

The list of candidates is rebuilt on restart. Explicit inbox decisions are saved with source
fingerprints. The first pass sends one summary notification for previously unmarked candidates.

Level one folders that do not hold FLACs themselves are containers (``Acquisti``, ``Bandcamp``):
their own folders and ZIPs are the candidates. Containers and empty candidates are remembered (in
memory) with their modification time and looked at again only when it changes (or on an explicit
check).
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Suspended, Workspace
from ..db.session import begin_write
from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from . import cueimport, general, history, processed, zipimport
from .events import EventBus
from .export import profiles as prof
from .paths import UnsafePathError, resolve_inside, to_rel
from .purchase_review import Review, Reviews
from .scan import counts_as_source, disc_number, natural_key
from .suspended import reserved

log = logging.getLogger("flacflow.purchases")

QUEUE = "manual_purchase_queue"
INBOX = "purchase_inbox_states"
SETTING_INTERVAL = "purchases_interval_min"
DEFAULT_INTERVAL_MIN = 5
MAX_INTERVAL_MIN = 24 * 60
SETTLE_SECONDS = 30  # a candidate touched more recently than this is probably still being copied
WALK_LIMIT = 5000  # entries looked at per candidate

PENDING, CONTAINER = "pending", "container"


HELD = ("ignored", "deferred", "processed")


def inbox_entry(states: dict[str, Any], path: str) -> dict[str, Any]:
    """The nearest decision wins, including an explicit restore under a held parent."""
    while True:
        if path in states:
            return states[path]
        if "/" not in path:
            return {}
        path = path.rsplit("/", 1)[0]


def automation_held(session: Session, path: str) -> bool:
    """An automatic job processes its entire tree. A single held album blocks the job."""
    states = prof.get_setting(session, INBOX, {})
    return (
        reserved(session, path)
        or inbox_entry(states, path).get("state") in HELD
        or any(p.startswith(path + "/") and v.get("state") in HELD for p, v in states.items())
        or path in prof.get_setting(session, QUEUE, [])
    )


def get_interval(session: Session) -> int:
    v = prof.get_setting(session, SETTING_INTERVAL, DEFAULT_INTERVAL_MIN)
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_INTERVAL_MIN else DEFAULT_INTERVAL_MIN


def validate_interval(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_INTERVAL_MIN:
        raise LocalizedValueError(Msg("purchases.interval_invalid", max=MAX_INTERVAL_MIN))
    return v


@dataclass
class Candidate:
    kind: str  # folder | zip
    path: str  # relative to the source
    size: int = 0
    mtime_ns: int = 0
    flac_count: int = 0
    signature: str = ""
    files: processed.Files = field(default_factory=dict)
    complete: bool = True
    settled: bool = True
    sidecars: processed.Files = field(default_factory=dict)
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


def _walk(root: Path, source: Path, disc_re: re.Pattern[str], *, review: Review | None = None) -> Candidate:
    """Bounded look at a folder: FLAC count, size and album folders (relative to the source)."""
    cand = Candidate("folder", to_rel(source, root))
    files = []
    newest = 0
    seen = 0
    with contextlib.suppress(OSError):
        newest = root.stat().st_mtime_ns

    def incomplete(_: OSError) -> None:
        cand.complete = False

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=incomplete):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        here = 0
        audio_names: set[str] = set()
        sheets: list[Path] = []
        for name in filenames:
            if review:
                review.check()
            seen += 1
            if name.startswith("."):
                continue
            audio = counts_as_source(dirpath, name)
            if audio or name.lower().endswith(".cue"):
                here += int(audio)
                try:
                    path = Path(dirpath, name)
                    if path.is_symlink():
                        cand.complete = False
                        continue
                    st = path.stat()
                    if audio:
                        audio_names.add(name)
                    else:
                        sheets.append(path)
                    cand.files[path.relative_to(source).as_posix()] = (st.st_size, st.st_mtime_ns)
                except OSError:
                    cand.complete = False
                    continue
                files.append((str(Path(dirpath, name).relative_to(root)), st.st_size, st.st_mtime_ns))
                cand.size += st.st_size
                newest = max(newest, st.st_mtime_ns)
        # Keep the original signature for manual decisions. Only the coverage check
        # and export review should ignore sheets that describe separate audio files.
        for sheet in sheets:
            if review:
                review.check()
            if cueimport.is_track_sidecar(sheet, audio_names):
                rel = sheet.relative_to(source).as_posix()
                cand.sidecars[rel] = cand.files.pop(rel)
        cand.flac_count += here
        with contextlib.suppress(OSError):
            newest = max(newest, os.stat(dirpath).st_mtime_ns)
        if here:
            d = Path(dirpath)
            if d != root and disc_number(d.name, disc_re) is not None:
                d = d.parent
            if d == root:
                cand.has_direct = True
        if seen >= WALK_LIMIT:
            cand.complete = False
            break
    cand.signature = hashlib.sha256(repr(sorted(files)).encode()).hexdigest()
    cand.mtime_ns = newest
    return cand


def _zip_candidate(p: Path, source: Path, disc_re: re.Pattern[str]) -> Candidate:
    rel = to_rel(source, p)
    st = p.stat()
    cand = Candidate("zip", rel, size=st.st_size, mtime_ns=st.st_mtime_ns)
    try:
        info = zipimport.browse_info(p, disc_re)
    except zipimport.ZipImportError:
        return cand  # unreadable (or still being written): no FLACs yet
    cand.files[rel] = (st.st_size, st.st_mtime_ns)
    cand.complete = not info.get("capped")
    cand.signature = f"{st.st_size}:{st.st_mtime_ns}"
    cand.flac_count = int(info["flac_count"])  # type: ignore[call-overload]
    cand.size = max(cand.size, int(info["size"]))  # type: ignore[call-overload]
    return cand


@dataclass
class Item:
    """An announced purchase (memory only)."""

    path: str  # relative to the source root
    kind: str  # folder | zip
    size: int
    flac_count: int
    found_at: datetime
    signature: str
    files: processed.Files = field(default_factory=dict)
    complete: bool = True
    updated: bool = False
    sidecars: processed.Files = field(default_factory=dict)


def _purchase_digest(root: Path, item: Candidate | Item, review: Review | None = None) -> str:
    """Bind a manual decision to every original path and byte, including CUE sidecars."""
    digest = hashlib.sha256()
    for rel, stamp in sorted((item.files | item.sidecars).items()):
        if review:
            review.update(path=rel)
        sha = processed.digest(root, rel, stamp, review.check if review else None)
        digest.update(rel.encode("utf-8") + b"\0" + sha.encode("ascii"))
    return digest.hexdigest()


@dataclass
class PurchaseWatcher:
    settings: Settings
    engine: Engine
    bus: EventBus
    notify: Callable[[str, dict[str, Any]], None] | None = None
    # new purchases found by a pass after the first one (DESIGN 14.11: the automatic mode)
    on_new: Callable[[list[str]], None] | None = None
    # outcome of the automatic mode for a purchase (memory only), shown next to it
    auto_state: Callable[[str], dict[str, Any] | None] | None = None
    settle_seconds: float = SETTLE_SECONDS
    reviews: Reviews = field(default_factory=Reviews)
    _thread: threading.Thread | None = None
    _stop: threading.Event = field(default_factory=threading.Event)
    _wake: threading.Event = field(default_factory=threading.Event)
    _scan_lock: threading.Lock = field(default_factory=threading.Lock)
    last_check: float | None = None
    last_error: str | None = None
    # in-memory state (DESIGN 14.6): purchases announced and candidates seen empty
    _items: dict[str, Item] = field(default_factory=dict)
    _memo: dict[str, tuple[str, int]] = field(default_factory=dict)  # path -> (pending|container, mtime)
    _first_pass: bool = True
    _restored: bool = False
    _check_lock: threading.Lock = field(default_factory=threading.Lock)
    _check: Review | None = None
    _undo: tuple[str, dict[str, Any], dict[str, Any]] | None = None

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
        while not self._stop.is_set():
            minutes = DEFAULT_INTERVAL_MIN
            try:
                with Session(self.engine) as s:
                    minutes = get_interval(s)
                if minutes > 0:
                    self.scan()
            except Exception as exc:  # noqa: BLE001 - the poller must survive anything
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("controllo nuovi acquisti non riuscito")
            self._wake.clear()
            if self._stop.is_set():  # (checked after the clear: a stop() in between is not lost)
                break
            wait = minutes * 60 if minutes > 0 else 3600
            self._wake.wait(wait)

    # -------------------------------------------------------------- scan

    @contextlib.contextmanager
    def checking(self) -> Iterator[Review]:
        """Keep the job visible through both the purchase pass and catalog rebuild."""
        with self._check_lock:
            task = Review()
            task.update(phase="sources", done=0, total=0)
            self._check = task
            self.bus.publish("purchases.check", {"running": True})
            try:
                yield task
            finally:
                self._check = None
                self.bus.publish("purchases.check", {"running": False})

    def confirmation_digests(
        self, paths: list[str], signatures: dict[str, str], review: Review,
    ) -> dict[str, str]:
        # Read large originals before acquiring JOB_SLOT. change_state checks the inventory again.
        result = {}
        root = self.settings.source.resolve()
        for index, path in enumerate(paths):
            item = self._items.get(path)
            if item and item.complete and item.files and item.signature == signatures.get(path):
                review.update(phase="sources", completed=index, purchases=len(paths), purchase=path)
                with contextlib.suppress(OSError, ValueError):
                    result[path] = _purchase_digest(root, item, review)
        return result

    def check_progress(self) -> dict[str, int | str] | None:
        task = self._check
        return task.progress if task else None

    def restore(self, session: Session) -> None:
        """Rebuild only recorded purchases for the picker. Never announce arrivals."""
        if self._restored or not processed.records(session, self.settings):
            return
        with self._scan_lock:
            if not self._restored:
                self._scan(False, restore=True)

    def scan(self, force: bool = False, *, task: Review | None = None) -> ScanResult:
        """One pass over the source; ``force`` re-examines empty candidates and containers."""
        with self._scan_lock:
            return self._scan(force, task=task)

    def _scan(self, force: bool, *, restore: bool = False, task: Review | None = None) -> ScanResult:
        source = self.settings.source
        res = ScanResult(at=time.time())
        if not source.is_dir():
            self._restored = False
            self.last_error = Msg("purchases.no_source")
            return res
        self.last_error = None
        src = source.resolve()
        first = self._first_pass
        with Session(self.engine) as s:
            states = dict(prof.get_setting(s, INBOX, {}))
            original = states.copy()
            cached = prof.get_setting(s, processed.preview_key(self.settings), {})
            preview = dict(cached)
            records = processed.records(s, self.settings)
            disc_re = re.compile(general.get_disc_regex(s, self.settings), re.IGNORECASE)
        # Revisit completed trees for additions, without rescanning unrelated purchases.
        watched = set()
        for path in records:
            parts = path.split("/", 2)
            watched.update((parts[0], "/".join(parts[:2])))
        alive: set[str] = set()
        updates: processed.Records = {}
        incomplete = False

        def entries(p: Path) -> list[os.DirEntry[str]]:
            nonlocal incomplete
            try:
                out = [
                    e for e in os.scandir(p)
                    if not e.name.startswith(".") and (
                        _is_dir(e) or (e.name.lower().endswith(".zip") and e.is_file(follow_symlinks=True))
                    )
                ]
            except OSError:
                incomplete = True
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
            nonlocal incomplete
            p = Path(e.path)
            if not inside_source(p):
                return
            rel = to_rel(src, p)
            if restore and (rel not in watched or (rel in self._items and self._items[rel].complete)):
                return
            alive.add(rel)
            is_zip = not _is_dir(e)
            try:
                mt = p.stat().st_mtime_ns
            except OSError:
                incomplete = True
                return
            previous = self._items.get(rel)
            if previous and not force and rel not in states and rel not in watched:
                return
            memo = self._memo.get(rel)
            if memo is not None and not force and memo[1] == mt:
                if memo[0] == CONTAINER:
                    for c in entries(p):
                        evaluate(c, 2)
                return
            if task:
                task.update(done=res.checked)
            res.checked += 1
            cand = _zip_candidate(p, src, disc_re) if is_zip else _walk(p, src, disc_re)
            if level == 1 and not is_zip and not cand.has_direct:
                self._items.pop(rel, None)
                if not restore:
                    self._memo[rel] = (CONTAINER, mt)  # holds albums, is not one
                for c in entries(p):
                    evaluate(c, 2)
                return
            if not cand.complete:
                incomplete = True
            if cand.complete and cand.files and records:
                try:
                    matched = processed.reconcile(src, cand.files, records, baseline=force)
                except (OSError, ValueError):
                    incomplete = True
                    cand.complete = False
                else:
                    updates.update(matched)
                    records.update(matched)
            covered = None
            if cand.complete and cand.files:
                covered, _ = processed.coverage(cand.files, records)
                if covered:
                    preview[rel] = covered
                else:
                    preview.pop(rel, None)
            if restore:
                if covered:
                    self._items[rel] = Item(rel, cand.kind, cand.size, cand.flac_count, datetime.now(UTC),
                                            cand.signature, cand.files, sidecars=cand.sidecars)
                return
            if not cand.flac_count:
                self._items.pop(rel, None)
                self._memo[rel] = (PENDING, mt)
                return
            if not settled(cand) and not covered:
                self._items.pop(rel, None)
                return  # being copied: look again at the next pass
            self._memo.pop(rel, None)
            saved = states.get(rel)
            was_processed = bool(saved and saved.get("state") == "processed")
            if saved and was_processed and cand.complete and saved.get("root") == str(src):
                same = saved.get("signature") == cand.signature
                expected = saved.get("sha256")
                if (same and force and not expected) or (not same and expected):
                    try:
                        actual = _purchase_digest(src, cand)
                    except (OSError, ValueError):
                        incomplete = True
                        return
                    if same or actual == expected:
                        saved = states[rel] = dict(saved, signature=cand.signature, sha256=actual)
            if previous and previous.signature == cand.signature and previous.complete == cand.complete:
                return
            self._items[rel] = Item(rel, cand.kind, cand.size, cand.flac_count, datetime.now(UTC),
                                    cand.signature, cand.files, cand.complete, was_processed, cand.sidecars)
            if saved and was_processed and not cand.complete:
                return
            if saved and was_processed and saved.get("root") != str(src):
                saved = None
            if saved:
                signature = saved.get("signature")
                if signature == cand.signature:
                    return
                # Upgrade provisional signatures written by the original catalog.
                if signature == f"fs:{mt}":
                    states[rel] = {**saved, "signature": cand.signature}
                    return
            states.pop(rel, None)
            if covered:
                return
            res.found.append(rel)

        for e in entries(src):
            evaluate(e, 1)
        if task:
            task.update(done=res.checked)
        if not incomplete and not restore:
            preview = {path: at for path, at in preview.items() if path in alive}
        if updates or preview != cached:
            with Session(self.engine) as s:
                begin_write(s)
                latest = processed.records(s, self.settings)
                # A concurrent cleanup may have replaced a record while we were reading files.
                fresh = {p: row for p, row in updates.items() if latest.get(p, {}).get("at") == row["at"]}
                if fresh:
                    prof.store_setting(s, processed.key(self.settings), {**latest, **fresh})
                if preview != cached:
                    prof.store_setting(s, processed.preview_key(self.settings), preview)
                s.commit()
        self._restored = not incomplete
        if restore:
            return res
        for rel in list(self._items):  # gone from the source (archived, deleted, moved): forget it
            if rel not in alive:
                del self._items[rel]
        for rel in list(self._memo):
            if rel not in alive:
                del self._memo[rel]
        states = {
            p: v
            for p, v in states.items()
            if incomplete or v.get("state") == "processed" or p in alive or (not (p.startswith("/") or ".." in p.split("/")) and (src / p).exists())
        }
        if states != original:
            with Session(self.engine) as s:
                prof.set_setting(s, INBOX, states)
        self._first_pass = False
        self.last_check = time.time()
        if res.found:
            self.bus.publish("purchases.changed", {"found": len(res.found)})
            if self.notify is not None:
                # after a restart there is no memory of what was announced: one summary (DESIGN 14.6)
                self.notify("purchases_new", {
                    "count": len(res.found), "names": [_name(p) for p in res.found], "summary": first,
                })
            # after a restart everything in /source looks new: only a purchase that arrives
            # while the app runs may start an automatic job (DESIGN 14.11)
            if self.on_new is not None and not first:
                try:
                    self.on_new(list(res.found))
                except Exception:  # noqa: BLE001
                    log.exception("modalità automatica non avviata")
        return res

    # -------------------------------------------------------------- queries / actions

    def preview_decisions(self, session: Session) -> tuple[dict[str, Any], set[str]]:
        """Display only. Cached decisions never authorize jobs or file changes."""
        states = self.decisions(session)
        pending = set()
        if not self._restored:
            for path, at in prof.get_setting(session, processed.preview_key(self.settings), {}).items():
                if not inbox_entry(states, path):
                    states[path] = {"state": "processed", "at": at}
            # Pre-upgrade records lack a purchase snapshot. Wait for the first full inventory.
            for path in processed.records(session, self.settings):
                pending.update(parent.as_posix() for parent in Path(path).parents)
                pending.add(path)
        return states, pending

    def decisions(self, session: Session) -> dict[str, Any]:
        states = dict(prof.get_setting(session, INBOX, {}))
        records = processed.records(session, self.settings)
        if records:
            for item in list(self._items.values()):
                if not item.complete:
                    continue
                at, changed = processed.coverage(item.files, records)
                prior = inbox_entry(states, item.path)
                if at and (not prior or (prior.get("restored_at") and at > prior["restored_at"])):
                    states[item.path] = {"state": "processed", "at": at, "signature": item.signature}
                elif changed and not prior:
                    states[item.path] = {"state": "inbox", "updated": True}
        return states

    def diagnosis(self, session: Session, path: str) -> dict[str, Any] | None:
        """Explain the last scan without walking a client-supplied path or starting a new scan."""
        item = self._items.get(path)
        if not item or not any(row["path"] == path for row in self.items(session)):
            return None
        saved = processed.records(session, self.settings)
        prior = inbox_entry(prof.get_setting(session, INBOX, {}), path)
        problems: dict[str, list[str]] = {}
        covered = 0
        for rel in sorted(item.files):
            problem = processed.issue(rel, item.files, saved)
            if problem is None:
                covered += 1
            else:
                reason, source = problem
                problems.setdefault(reason, []).append(source)
        return {
            "complete": item.complete, "total": len(item.files), "covered": covered, "problems": problems,
            "restored": prior.get("state") == "inbox", "attention": prior.get("state") == "attention",
        }

    def review(self, session: Session, task: Review, paths: set[str] | None = None, *,
               issues: dict[str, dict[str, list[str]]] | None = None) -> dict[str, str]:
        visible = {i["path"] for i in self.items(session) if i["state"] == "inbox"}
        if paths is not None:
            visible.intersection_update(paths)
        candidates = [i for i in list(self._items.values()) if i.path in visible]
        task.update(total=sum(len(i.files) for i in candidates), purchases=len(candidates), done=0, completed=0)
        result = {}
        done = 0
        for index, item in enumerate(candidates):
            task.update(purchase=item.path, completed=index)
            matched = history.matching_previous_sources(
                session, self.settings, item.files, task.check,
                lambda index, rel, offset=done: task.update(done=offset + index, path=rel),
                issues=issues.setdefault(item.path, {}) if issues is not None else None,
            )
            full = item.complete and matched and len(matched) == len(item.files)
            result[item.path] = "full" if full else "partial" if matched else "none"
            done += len(item.files)
            task.update(done=done, completed=index + 1, path="")
        return result

    def items(self, session: Session, *, include_held: bool = False) -> list[dict[str, Any]]:
        """Purchases to process, newest first: not ignored, not the open workspace, still present."""
        # (the internal workspace of an automatic job does not hide its purchase: it shows its state)
        ws = session.exec(
            select(Workspace).where(col(Workspace.automatic).is_(False)).order_by(col(Workspace.id))
        ).first()
        ws_roots = (
            ws.source_roots
            if ws is not None and ws.source_roots
            else ([ws.root_rel] if ws is not None else [])
        )
        states = self.decisions(session)
        ws_roots = [*ws_roots, *(p for i in session.exec(select(Suspended.info)) for p in i["roots"])]
        out: list[tuple[datetime, dict[str, Any]]] = []
        for r in list(self._items.values()):
            saved = inbox_entry(states, r.path)
            state = saved.get("state", "inbox")
            ws_open = any(
                root == "" or r.path == root or r.path.startswith(root + "/")
                for root in ws_roots
            )
            if (not include_held and state in HELD) or ws_open:
                continue
            if not (self.settings.source / r.path).exists():
                continue
            out.append((r.found_at, {
                "state": state,
                "signature": r.signature if r.complete else None,
                "processed_at": saved.get("at"),
                "updated": r.updated or saved.get("updated", False),
                "reason": saved.get("reason"),
                "id": r.path,
                "path": r.path,
                "name": _name(r.path),
                "kind": r.kind,
                "size": r.size,
                "flac_count": r.flac_count,
                "found_at": r.found_at.isoformat(),
                "auto": self.auto_state(r.path) if self.auto_state is not None else None,
            }))
        out.sort(key=lambda x: x[0], reverse=True)
        return [d for _, d in out]

    def ignore(self, session: Session, paths: list[str] | None) -> int:
        return self.set_state(session, paths, "ignored")

    def set_state(self, session: Session, paths: list[str] | None, state: str, reason=None) -> int:
        return self.change_state(session, paths, state, reason)[0]

    def change_state(
        self, session: Session, paths: list[str] | None, state: str, reason=None, *, undoable: bool = False,
        signatures: dict[str, str] | None = None, matched: set[str] | None = None,
        review: Review | None = None, digests: dict[str, str] | None = None,
    ) -> tuple[int, str | None]:
        with self._scan_lock:
            before = prof.get_setting(session, INBOX, {})
            states = dict(before)
            records = processed.records(session, self.settings) if state == "inbox" else {}
            available = {i["path"] for i in self.items(session)} if state == "processed" else set()
            selected = paths if paths is not None else [i["path"] for i in self.items(session)]
            disc_re = re.compile(general.get_disc_regex(session, self.settings), re.IGNORECASE)
            source = self.settings.source
            updated = 0
            for index, path in enumerate(selected):
                if review:
                    review.update(phase="sources", completed=index, purchases=len(selected), purchase=path, path="")
                try:
                    resolved = resolve_inside(source, path)
                    path = to_rel(source, resolved)
                    if resolved.is_dir():
                        candidate = _walk(resolved, source, disc_re, review=review)
                        if state == "processed" and not candidate.complete:
                            continue
                        sig = candidate.signature
                    elif resolved.is_file() and resolved.suffix.lower() == ".zip":
                        st = resolved.stat()
                        sig = f"{st.st_size}:{st.st_mtime_ns}"
                    else:
                        continue
                except (UnsafePathError, OSError):
                    continue
                if state == "processed":
                    item = self._items.get(path)
                    if (path not in available or not item or not item.complete or not item.files
                            or item.signature != sig or (signatures or {}).get(path) != sig):
                        continue
                if state in (*HELD, "inbox"):
                    # Folder actions also cover previously triaged children. Preserve
                    # independent attention reports from automatic processing.
                    for child in list(states):
                        if child.startswith(path + "/") and states[child].get("state") != "attention":
                            del states[child]
                if state == "inbox":
                    states.pop(path, None)
                    # Restore must override earlier exports, even after an intervening ignore.
                    item = self._items.get(path)
                    if item and processed.coverage(item.files, records)[0]:
                        states[path] = {"state": "inbox", "signature": sig, "restored_at": datetime.now(UTC).isoformat()}
                    elif inbox_entry(states, path).get("state") in HELD:
                        states[path] = {"state": "inbox", "signature": sig, "reason": None}
                else:
                    states[path] = {"state": state, "signature": sig, "reason": reason}
                    if state == "processed":
                        origin = "history" if matched and path in matched else "manual"
                        states[path].update(at=datetime.now(UTC).isoformat(), origin=origin, root=str(source.resolve()))
                        if digests and path in digests:
                            states[path]["sha256"] = digests[path]
                updated += 1
            if review:
                review.finish()
            token = None
            if updated and states != before:
                prof.set_setting(session, INBOX, states)
                # A folder decision may remove child overrides. Save the original decisions,
                # including reasons and signatures, without trusting client-supplied history.
                token = secrets.token_urlsafe() if undoable else None
                self._undo = (token, before, states) if token else None
                self.bus.publish("purchases.changed", {})
            return updated, token

    def undo_state(self, session: Session, token: str) -> bool:
        with self._scan_lock:
            if self._undo is None or self._undo[0] != token:
                return False
            _, before, after = self._undo
            self._undo = None
            if prof.get_setting(session, INBOX, {}) != after:
                return False
            prof.set_setting(session, INBOX, before)
            self.bus.publish("purchases.changed", {})
            return True

    def mark_attention(self, path: str, reason: Any) -> None:
        with Session(self.engine) as session:
            self.set_state(session, [path], "attention", reason)

    def queue(self, session: Session) -> list[str]:
        return list(prof.get_setting(session, QUEUE, []))

    def edit_queue(self, session: Session, paths: list[str], add: bool) -> None:
        queue = self.queue(session)
        if add:
            available = {i["path"] for i in self.items(session)}
            queue.extend(p for p in dict.fromkeys(paths) if p in available and p not in queue)
        else:
            queue = [p for p in queue if p not in paths]
        prof.set_setting(session, QUEUE, queue)
        self.bus.publish("purchases.changed", {})

    def view(self, session: Session) -> dict[str, Any]:
        all_items = self.items(session, include_held=True)
        items = [i for i in all_items if i["state"] in ("inbox", "attention")]
        return {
            "items": items,
            "queue": self.queue(session),
            "held": [i for i in all_items if i["state"] in HELD],
            "count": len(items),
            "interval_min": get_interval(session),
            "last_check": datetime.fromtimestamp(self.last_check, UTC).isoformat() if self.last_check else None,
            "error": self.last_error,
        }


def _name(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1]
