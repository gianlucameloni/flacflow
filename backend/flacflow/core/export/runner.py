"""Background export job: thread pool + subprocess encoders, SSE events, cancel, DB report."""

from __future__ import annotations

import contextlib
import hashlib
import os
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ...db.models import (
    Album,
    Change,
    Changeset,
    EncoderProfile,
    ExportItem,
    ExportProfile,
    ExportRun,
    Picture,
    Track,
    Workspace,
    utcnow,
)
from ...settings import Settings
from .. import history as hist
from .. import overlay, sources
from .. import replaygain as rgm
from .. import tags as T
from ..events import EventBus
from ..paths import UnsafePathError, resolve_inside, split_zip_rel
from ..procgate import ProcessGate
from ..providers import load_book
from ..summary import album_summary, effective_disc
from . import destinations as dst
from . import extras as ex
from . import playlists as pl
from .flac_writer import LEGACY_TMP_MARK, TMP_MARK, Cancelled, PictureSpec, tmp_path_for, write_flac
from .images import CoverOptions, PreparedImage, prepare, prepare_cover_jpg
from .lossy_encoder import write_lossy
from .mp3_encoder import ProcessRegistry, write_mp3
from .planner import ExportPlan
from .profiles import DESTINATIONS, MANIFEST_NAME, DestinationConfig, OpusConfig, load_configs
from .verify import VerifyCancelled, verify_flac, verify_lossy, verify_mp3

TERMINAL = ("written", "verified", "verify_failed", "skipped", "error", "cancelled")


class ExportBusy(Exception):
    pass


class ExportError(Exception):
    pass


# ------------------------------------------------------------------ jobs (immutable snapshots)


@dataclass
class PicRef:
    hash: str
    ext: str
    mime: str
    pic_type: int
    description: str


@dataclass
class AlbumRef:
    """Display/identity data of the source album, recorded in the history."""

    folder_rel: str = ""
    title: str = ""
    artist: str = ""


@dataclass
class TrackJob:
    item_id: int
    album_id: int
    destination: str
    src: Path
    dest: Path
    path: str
    tags: T.Tags
    pictures: list[PicRef]
    sample_rate: int
    channels: int
    duration: float = 0.0
    forced: bool = False
    src_rel: str = ""
    src_size: int = 0
    album: AlbumRef = field(default_factory=AlbumRef)
    track_id: int = 0
    # outcome, filled in by the worker: fingerprint (size, mtime_ns, sha256), status, message
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


@dataclass
class CoverJob:
    item_id: int
    album_id: int
    destination: str
    dest: Path
    path: str
    pictures: list[PicRef]
    fallback_file: Path | None
    album: AlbumRef = field(default_factory=AlbumRef)
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


@dataclass
class ExtraJob:
    """A file copied next to the album (DESIGN 13.7)."""

    item_id: int
    album_id: int
    destination: str
    src: Path
    dest: Path
    path: str
    src_rel: str
    src_size: int
    src_mtime_ns: int
    album: AlbumRef = field(default_factory=AlbumRef)
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


@dataclass
class ManifestJob:
    """``flacflow.json`` of one album folder, written after every other file (DESIGN 13.8)."""

    item_id: int
    album_id: int
    destination: str
    dest: Path
    path: str
    folder: str  # relative to the base path
    meta: dict[str, Any]  # provider, source, profile, album, rules, version
    members: list[Any] = field(default_factory=list)  # the jobs whose files it describes
    album: AlbumRef = field(default_factory=AlbumRef)
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


@dataclass
class PlaylistJob:
    """``<album>.m3u8`` of one album folder, written once its tracks are in place (DESIGN 13.11)."""

    item_id: int
    album_id: int
    destination: str
    dest: Path
    path: str
    folder: str  # relative to the base path
    members: list[TrackJob] = field(default_factory=list)
    album: AlbumRef = field(default_factory=AlbumRef)
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


Job = TrackJob | CoverJob | ExtraJob | ManifestJob | PlaylistJob


@dataclass
class RunConfig:
    policy: str
    cfgs: dict[str, DestinationConfig]
    encoder: EncoderProfile | None
    pictures_dir: Path
    max_workers: int
    hist_run_id: int | None = None
    # previous exports in other paths, per job key ("track", track_id, dest) / ("cover", album_id, dest)
    previous: dict[tuple[str, int, str], list[hist.PreviousExport]] = field(default_factory=dict)
    delete: dict[str, bool] = field(default_factory=dict)
    exclude: set[str] = field(default_factory=set)
    include_md5: set[str] = field(default_factory=set)  # opt-in for "probable" (md5) matches
    targets: hist.TargetSet = field(default_factory=lambda: hist.TargetSet([]))  # all planned files
    bases: dict[str, Path] = field(default_factory=dict)  # destination -> effective base path
    forbid: Callable[[Path], str | None] | None = None  # "never write/delete here" guard
    # ReplayGain stage (DESIGN 12.3): per album the tracks to measure; empty when the option is off
    rg_albums: list[rgm.AlbumRequest] = field(default_factory=list)


def summarize(
    rows: Iterable[tuple[int | None, str, str, str, str]],
) -> dict[str, Any]:
    """Counters from ``(album_id, album_name, destination, kind, status)`` rows."""
    totals: dict[str, int] = defaultdict(int)
    by_dest: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    by_kind: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    albums: dict[int | None, dict[str, Any]] = {}
    for album_id, name, dest, kind, status in rows:
        by_kind[kind]["total"] += 1
        by_kind[kind][status] += 1
        totals["total"] += 1
        totals[status] += 1
        by_dest[dest]["total"] += 1
        by_dest[dest][status] += 1
        a = albums.setdefault(
            album_id,
            {"album_id": album_id, "name": name, "total": 0, "done": 0, "written": 0,
             "verified": 0, "verify_failed": 0, "skipped": 0, "error": 0, "cancelled": 0},
        )
        a["total"] += 1
        if status in TERMINAL:
            a["done"] += 1
            a[status] += 1
    done = sum(totals[s] for s in TERMINAL)
    return {
        "totals": {**{s: totals[s] for s in ("pending", "running", *TERMINAL)},
                   "total": totals["total"], "done": done},
        "by_destination": {d: dict(v) for d, v in by_dest.items()},
        "by_kind": {k: dict(v) for k, v in by_kind.items()},
        "albums": list(albums.values()),
    }


@dataclass
class ExportManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    registry: ProcessRegistry = field(default_factory=ProcessRegistry)
    gate: ProcessGate | None = None
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _start_lock: threading.Lock = field(default_factory=threading.Lock)
    _tmps: set[Path] = field(default_factory=set)
    _rows: dict[int, tuple[int | None, str, str, str, str]] = field(default_factory=dict)
    _running: dict[int, tuple[str, str, str]] = field(default_factory=dict)
    _run_id: int | None = None
    _started: float = 0.0
    _last_emit: float = 0.0
    _rg: dict[str, Any] | None = None  # ReplayGain stage progress {"done", "total", "active"}
    _rg_report: dict[str, Any] | None = None
    # notification hook ``(event, data)``; must never raise into the export
    on_event: Callable[[str, dict[str, Any]], None] | None = None

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = ProcessGate(self.settings.max_encoders)

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def active_run_id(self) -> int | None:
        return self._run_id if self.is_running() else None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            rows = list(self._rows.values())
            current = [
                {"destination": d, "path": p, "stage": st} for d, p, st in self._running.values()
            ]
            started = self._started
        snap = summarize(rows)
        done = snap["totals"]["done"]
        total = snap["totals"]["total"]
        elapsed = time.monotonic() - started if started else 0.0
        snap["current"] = current
        snap["rg_progress"] = dict(self._rg) if self._rg else None
        snap["eta_seconds"] = round(elapsed / done * (total - done)) if done and elapsed else None
        return snap

    # -------------------------------------------------------------- startup

    def recover(self) -> None:
        hist.close_orphan_runs(self.engine)
        interrupted: list[str] = []
        with Session(self.engine) as s:
            for run in s.exec(select(ExportRun).where(ExportRun.status == "running")).all():
                interrupted.append(run.profile_name)
                run.status = "interrupted"
                run.finished_at = utcnow()
                run.error = "Export interrotto da un riavvio."
                s.add(run)
                for it in s.exec(
                    select(ExportItem).where(ExportItem.run_id == run.id)
                ).all():
                    if it.status in ("pending", "running"):
                        it.status = "cancelled"
                        it.message = "Interrotto"
                        s.add(it)
            s.commit()
        for name in interrupted:
            self._notify("export_failed", {"status": "interrupted", "profile_name": name,
                                           "error": "Export interrotto da un riavvio."})

    def _notify(self, event: str, data: dict[str, Any]) -> None:
        if self.on_event is None:
            return
        with contextlib.suppress(Exception):  # a notification must never disturb an export
            self.on_event(event, data)

    def _notify_finished(self, run_id: int, status: str, error: str | None) -> None:
        if self.on_event is None:
            return
        with Session(self.engine) as s:
            run = s.get(ExportRun, run_id)
            name = run.profile_name if run is not None else ""
            errs = [
                f"{i.path}: {i.message}" if i.message else i.path
                for i in s.exec(
                    select(ExportItem).where(
                        ExportItem.run_id == run_id, col(ExportItem.status).in_(("error", "verify_failed"))
                    ).limit(3)
                ).all()
            ]
        if status == "done":
            self._notify("export_finished", {
                "run_id": run_id, "profile_name": name,
                "totals": self.snapshot()["totals"], "errors": errs,
            })
        else:
            self._notify("export_failed", {
                "run_id": run_id, "profile_name": name, "status": status,
                "error": error or (errs[0] if errs else None),
            })

    def purge_stale_temps(self) -> int:
        """Delete temp files of interrupted exports (never those of an active run)."""
        with self._lock:
            active = set(self._tmps)
        guard = dst.Guard(self.settings)
        return purge_temp_files(self.settings.allowed_roots, active, guard.dir_problem)

    # -------------------------------------------------------------- start / cancel

    def start(
        self,
        session: Session,
        ws: Workspace,
        plan: ExportPlan,
        profile: ExportProfile,
        policy: str,
        encoder: EncoderProfile | None,
        delete_previous: dict[str, Any] | None = None,
    ) -> ExportRun:
        # the check and the thread start are one critical section: two parallel POSTs cannot
        # both pass ``is_running()``
        with self._start_lock:
            if self.is_running():
                raise ExportBusy("Un export è già in corso.")
            return self._start(session, ws, plan, profile, policy, encoder, delete_previous)

    def _start(
        self,
        session: Session,
        ws: Workspace,
        plan: ExportPlan,
        profile: ExportProfile,
        policy: str,
        encoder: EncoderProfile | None,
        delete_previous: dict[str, Any] | None = None,
    ) -> ExportRun:
        cfgs = load_configs(profile)
        if encoder is not None:  # plain copy: the ORM instance expires with the session
            encoder = EncoderProfile(
                name=encoder.name, mode=encoder.mode, vbr_quality=encoder.vbr_quality,
                min_bitrate=encoder.min_bitrate, max_bitrate=encoder.max_bitrate,
                bitrate=encoder.bitrate, crc=encoder.crc, id3_version=encoder.id3_version,
                id3v1=encoder.id3v1,
            )
        tracks = {
            t.id: t
            for t in session.exec(select(Track).where(Track.workspace_id == ws.id)).all()
        }
        albums = {
            a.id: a for a in session.exec(select(Album).where(Album.workspace_id == ws.id)).all()
        }
        pics = {p.hash: p for p in session.exec(select(Picture)).all()}

        def refs(t: Track) -> list[PicRef]:
            out = []
            for r in t.current_pictures:
                p = pics.get(r["hash"])
                if p is not None:
                    out.append(PicRef(p.hash, p.ext, p.mime, int(r.get("type", 3)), r.get("description", "")))
            return out

        run = ExportRun(
            workspace_id=ws.id,  # type: ignore[arg-type]
            profile_name=plan.profile_name,
            destinations=list(plan.destinations),
            policy=policy,
        )
        session.add(run)
        session.flush()
        hist_run_id = hist.start_run(session, ws.root_rel, plan.profile_name, plan.destinations)
        run.hist_run_id = hist_run_id
        session.add(run)
        by_album_tracks: dict[int, list[Track]] = defaultdict(list)
        for t in tracks.values():
            by_album_tracks[t.album_id].append(t)
        album_refs: dict[int, AlbumRef] = {}
        for a in albums.values():
            summ = album_summary(a, by_album_tracks.get(a.id, []))  # type: ignore[arg-type]
            album_refs[a.id] = AlbumRef(a.folder_rel, summ["name"] or summ["folder_name"], summ["artist"] or "")  # type: ignore[index]

        jobs: list[Job] = []
        rows: dict[int, tuple[int | None, str, str, str, str]] = {}
        for it in plan.items:
            t = tracks[it.track_id]
            name = plan.albums.get(it.album_id, "")
            row = ExportItem(
                run_id=run.id,  # type: ignore[arg-type]
                album_id=it.album_id,
                album_name=name,
                track_id=it.track_id,
                destination=it.destination,
                src_rel=it.src_rel,
                path=it.path,
                base_path=str(plan.bases[it.destination]),
                forced=it.forced,
                verify_enabled=cfgs[it.destination].verify,
            )
            src_path = sources.resolve_source(self.settings, t.rel_path)
            row.track_digest = overlay.track_digest(t)
            try:
                st = src_path.stat()
                row.src_size, row.src_mtime_ns = st.st_size, st.st_mtime_ns
            except OSError:
                row.src_size, row.src_mtime_ns = t.size, t.mtime_ns
            session.add(row)
            session.flush()
            root = plan.bases[it.destination]
            jobs.append(
                TrackJob(
                    row.id,  # type: ignore[arg-type]
                    it.album_id,
                    it.destination,
                    src_path,
                    resolve_inside(root, it.path),
                    it.path,
                    {k: list(v) for k, v in t.current_tags.items()},
                    refs(t),
                    t.sample_rate,
                    t.channels,
                    t.duration,
                    it.forced,
                    t.rel_path,
                    row.src_size or t.size,
                    album_refs[it.album_id],
                    it.track_id,
                )
            )
            rows[row.id] = (it.album_id, name, it.destination, "track", "pending")  # type: ignore[index]
        for c in plan.covers:
            name = plan.albums.get(c.album_id, "")
            row = ExportItem(
                run_id=run.id,  # type: ignore[arg-type]
                album_id=c.album_id,
                album_name=name,
                track_id=None,
                kind="cover",
                destination=c.destination,
                src_rel="",
                path=c.path,
                base_path=str(plan.bases[c.destination]),
                verify_enabled=cfgs[c.destination].verify,
            )
            if c.shared:  # the other destination writes this very file: once is enough
                row.status = "skipped"
                row.message = "Condiviso: cover.jpg scritto una sola volta (altra destinazione)"
            session.add(row)
            session.flush()
            if c.shared:
                rows[row.id] = (c.album_id, name, c.destination, "cover", "skipped")  # type: ignore[index]
                continue
            album = albums[c.album_id]
            cand = sorted(by_album_tracks[c.album_id], key=lambda t: t.position)
            front: list[PicRef] = []
            for t in cand:
                r = refs(t)
                if r:
                    front = r
                    break
            fb = None
            if album.cover_file:
                try:
                    fb = sources.resolve_source(self.settings, album.cover_file)
                except UnsafePathError:
                    fb = None
            jobs.append(
                CoverJob(
                    row.id,  # type: ignore[arg-type]
                    c.album_id,
                    c.destination,
                    resolve_inside(plan.bases[c.destination], c.path),
                    c.path,
                    front,
                    fb,
                    album_refs[c.album_id],
                )
            )
            rows[row.id] = (c.album_id, name, c.destination, "cover", "pending")  # type: ignore[index]
        # extra files and manifests (FLAC destination only)
        for e in plan.extras:
            name = plan.albums.get(e.album_id, "")
            row = ExportItem(
                run_id=run.id,  # type: ignore[arg-type]
                album_id=e.album_id,
                album_name=name,
                track_id=None,
                kind="extra",
                destination=e.destination,
                src_rel=e.src_rel,
                path=e.path,
                base_path=str(plan.bases[e.destination]),
                verify_enabled=cfgs[e.destination].verify,
                src_size=e.size,
                src_mtime_ns=e.mtime_ns,
            )
            session.add(row)
            session.flush()
            jobs.append(
                ExtraJob(
                    row.id,  # type: ignore[arg-type]
                    e.album_id,
                    e.destination,
                    e.src,
                    resolve_inside(plan.bases[e.destination], e.path),
                    e.path,
                    e.src_rel,
                    e.size,
                    e.mtime_ns,
                    album_refs[e.album_id],
                )
            )
            rows[row.id] = (e.album_id, name, e.destination, "extra", "pending")  # type: ignore[index]
        if plan.manifests:
            book = load_book(session)
            for mf in plan.manifests:
                name = plan.albums.get(mf.album_id, "")
                row = ExportItem(
                    run_id=run.id,  # type: ignore[arg-type]
                    album_id=mf.album_id,
                    album_name=name,
                    track_id=None,
                    kind="manifest",
                    destination=mf.destination,
                    path=mf.path,
                    base_path=str(plan.bases[mf.destination]),
                    verify_enabled=cfgs[mf.destination].verify,
                )
                session.add(row)
                session.flush()
                prefix = mf.folder + "/"
                job = ManifestJob(
                    row.id,  # type: ignore[arg-type]
                    mf.album_id,
                    mf.destination,
                    resolve_inside(plan.bases[mf.destination], mf.path),
                    mf.path,
                    mf.folder,
                    self._manifest_meta(
                        ws, albums[mf.album_id], by_album_tracks[mf.album_id], plan, book, session
                    ),
                    [
                        j for j in jobs
                        if not isinstance(j, ManifestJob) and j.album_id == mf.album_id
                        and j.destination == mf.destination and j.path.startswith(prefix)
                    ],
                    album_refs[mf.album_id],
                )
                jobs.append(job)
                rows[row.id] = (mf.album_id, name, mf.destination, "manifest", "pending")  # type: ignore[index]
        for pi in plan.playlists:
            name = plan.albums.get(pi.album_id, "")
            row = ExportItem(
                run_id=run.id,  # type: ignore[arg-type]
                album_id=pi.album_id,
                album_name=name,
                track_id=None,
                kind="playlist",
                destination=pi.destination,
                path=pi.path,
                base_path=str(plan.bases[pi.destination]),
                verify_enabled=cfgs[pi.destination].verify,
            )
            session.add(row)
            session.flush()
            prefix = pi.folder + "/"
            jobs.append(
                PlaylistJob(
                    row.id,  # type: ignore[arg-type]
                    pi.album_id,
                    pi.destination,
                    resolve_inside(plan.bases[pi.destination], pi.path),
                    pi.path,
                    pi.folder,
                    [
                        j for j in jobs
                        if isinstance(j, TrackJob) and j.album_id == pi.album_id
                        and j.destination == pi.destination and j.path.startswith(prefix)
                    ],
                    album_refs[pi.album_id],
                )
            )
            rows[row.id] = (pi.album_id, name, pi.destination, "playlist", "pending")  # type: ignore[index]
        dp = delete_previous or {}
        previous: dict[tuple[str, int, str], list[hist.PreviousExport]] = defaultdict(list)
        gone: list[int] = []
        for pe in plan.previous:
            if pe.state == "missing":
                gone.append(pe.history_id)
            key = (
                ("track", pe.track_id, pe.destination) if pe.kind == "track"
                else ("cover", pe.album_id, pe.destination) if pe.kind == "cover"
                else ("aux", pe.album_id, pe.destination)
            )
            previous[key].append(pe)  # type: ignore[index]
        session.commit()
        session.refresh(run)
        hist.mark_removed(self.engine, gone, "Già rimosso")

        cfg = RunConfig(
            policy, cfgs, encoder, self.settings.pictures_dir, max(1, self.settings.max_encoders),
            hist_run_id, dict(previous),
            {d: bool(dp.get(d)) for d in DESTINATIONS}, set(dp.get("exclude") or []),
            set(dp.get("include_md5") or []), hist.TargetSet(plan.target_paths()),
            dict(plan.bases), dst.Guard(self.settings, sources.guard_dir(self.settings, ws)).dir_problem,
        )
        cfg.rg_albums = self._rg_requests(jobs, cfg, by_album_tracks, album_refs)
        with self._lock:
            self._rows = rows
            self._running = {}
            self._run_id = run.id
            self._started = time.monotonic()
        self._cancel.clear()
        self._rg = None
        self._rg_report = None
        self._thread = threading.Thread(
            target=self._run, args=(run.id, jobs, cfg), name="export-run", daemon=True
        )
        self._thread.start()
        self.bus.publish("export.started", {"run_id": run.id})
        return run

    def _manifest_meta(
        self, ws: Workspace, album: Album, tracks: list[Track], plan: ExportPlan,
        book: Any, session: Session,
    ) -> dict[str, Any]:
        """Everything ``flacflow.json`` says apart from the files (snapshot taken at the start)."""
        summ = album_summary(album, tracks)
        prov = book.providers.get(album.provider_id) if album.provider_id is not None else None
        date = Counter(
            v for v in (T.get_first(t.current_tags, "DATE") or T.get_first(t.current_tags, "YEAR")
                        for t in tracks) if v
        ).most_common(1)
        z = split_zip_rel(album.folder_rel)
        source: dict[str, Any] = (
            {"kind": "zip", "path": z[1].strip("/"), "zip": z[0]} if z
            else {"kind": "folder", "path": album.folder_rel}
        )
        ids = [t.id for t in tracks]
        rules: list[dict[str, str]] = []
        for cs in session.exec(
            select(Changeset)
            .join(Change, col(Change.changeset_id) == col(Changeset.id))
            .where(
                Changeset.workspace_id == ws.id,
                Changeset.seq <= ws.undo_cursor,
                col(Changeset.kind).in_(("pipeline", "bulk")),
                col(Change.track_id).in_(ids),
            )
            .order_by(col(Changeset.seq))
            .distinct()
        ).all():
            entry = {"type": cs.kind, "label": cs.label}
            if entry not in rules:
                rules.append(entry)
        return {
            "version": self.settings.version,
            "provider": prov.name if prov is not None else None,
            "source": source,
            "profile": plan.profile_name,
            "album": {
                "artist": summ["artist"],
                "album": summ["name"],
                "date": date[0][0] if date else None,
                "discs": len({effective_disc(t) or 1 for t in tracks}),
                "tracks": len(tracks),
            },
            "rules": rules,
        }

    def _rg_requests(
        self,
        jobs: list[Job],
        cfg: RunConfig,
        by_album_tracks: dict[int, list[Track]],
        album_refs: dict[int, AlbumRef],
    ) -> list[rgm.AlbumRequest]:
        """One request per album that needs ReplayGain on some destination. The album is the
        workspace grouping, all its tracks (not only the exported ones) count for the album gain."""
        wanted: dict[int, set[int]] = defaultdict(set)
        album_mode: set[int] = set()
        for j in jobs:
            if not isinstance(j, TrackJob):
                continue
            mode = cfg.cfgs[j.destination].replaygain
            if mode != "off":
                wanted[j.album_id].add(j.track_id)
                if mode == "album":
                    album_mode.add(j.album_id)
        out = []
        for album_id, ids in wanted.items():
            tracks = sorted(by_album_tracks.get(album_id, []), key=lambda t: t.position)
            try:
                srcs = [
                    rgm.RGSource(t.id, t.rel_path, sources.resolve_source(self.settings, t.rel_path),  # type: ignore[arg-type]
                                 t.sample_rate, t.channels)
                    for t in tracks
                ]
            except UnsafePathError:
                continue
            ref = album_refs[album_id]
            name = f"{ref.artist or '?'} — {ref.title or ref.folder_rel}"
            out.append(rgm.AlbumRequest(album_id, name, srcs, ids, album_id in album_mode))
        return out

    def cancel(self) -> bool:
        if not self.is_running():
            return False
        self._cancel.set()
        self.registry.kill_all()
        return True

    def shutdown(self) -> None:
        if self.is_running():
            self.cancel()
            if self._thread:
                self._thread.join(timeout=10)

    # -------------------------------------------------------------- job

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise Cancelled

    def _set_status(
        self, run_id: int, item_id: int, status: str, message: str | None = None
    ) -> None:
        with self._lock:
            row = self._rows.get(item_id)
            if row is not None:
                self._rows[item_id] = (*row[:4], status)  # type: ignore[assignment]
        with Session(self.engine) as s:
            it = s.get(ExportItem, item_id)
            if it is not None:
                it.status = status
                it.message = message
                s.add(it)
                s.commit()

    def _emit(self, run_id: int, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("export.progress", {"run_id": run_id, **self.snapshot()})

    def _run(self, run_id: int, jobs: list[Job], cfg: RunConfig) -> None:
        error: str | None = None
        report: dict[str, Any] | None = None
        try:
            if cfg.rg_albums:
                self._replaygain_stage(run_id, jobs, cfg)
            # tracks first (album order), cover.jpg and extra files after them (no ordering among
            # them), the manifests last: each one describes the files its album really got
            rest = [j for j in jobs if not isinstance(j, ManifestJob | PlaylistJob)]
            ordered = sorted(rest, key=lambda j: isinstance(j, CoverJob | ExtraJob))
            with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
                list(pool.map(lambda j: self._do(run_id, j, cfg), ordered))
            for j in jobs:
                if isinstance(j, ManifestJob | PlaylistJob):
                    self._do(run_id, j, cfg)
            # old files in other paths go only after every write is over (no directory is being
            # created while empty ones are pruned) and only for files that ended up exported
            report = self._apply_previous(run_id, jobs, cfg)
        except Cancelled:
            pass  # cancelled during the ReplayGain stage: everything is still pending
        except Exception as exc:  # noqa: BLE001 - never leave the run in 'running'
            error = f"{type(exc).__name__}: {exc}"
        finally:
            self._rg = None
            cancelled = self._cancel.is_set()
            with self._lock:
                pending = [i for i, r in self._rows.items() if r[4] in ("pending", "running")]
            for item_id in pending:
                self._set_status(run_id, item_id, "cancelled", "Annullato")
            self._remove_tmps()
            with Session(self.engine) as s:
                run = s.get(ExportRun, run_id)
                if run is not None:
                    run.status = "error" if error else ("cancelled" if cancelled else "done")
                    run.error = error
                    run.finished_at = utcnow()
                    run.previous_report = report
                    run.replaygain_report = self._rg_report
                    s.add(run)
                    s.commit()
            if cfg.hist_run_id is not None:
                hist.finish_run(self.engine, cfg.hist_run_id)
            self._emit(run_id, force=True)
            self.bus.publish("export.finished", {"run_id": run_id})
            self._notify_finished(
                run_id, "error" if error else ("cancelled" if cancelled else "done"), error
            )

    def _replaygain_stage(self, run_id: int, jobs: list[Job], cfg: RunConfig) -> None:
        """Measure (or fetch from the cache) loudness, then put the ReplayGain tags into the jobs'
        tags before any file is written. Each album/track is measured once for both destinations."""
        assert self.gate is not None
        self._rg_report = None

        def progress(done: int, total: int) -> None:
            self._rg = {"done": done, "total": total, "active": True}
            self._emit(run_id)

        calc = rgm.ReplayGainCalculator(
            self.engine, self.gate, self.registry, self._cancel, progress, cfg.max_workers
        )
        self._rg = {"done": 0, "total": 0, "active": True}
        self._emit(run_id, force=True)
        results = calc.run(cfg.rg_albums)
        by_album = {r.album_id: r for r in results}
        for j in jobs:
            if not isinstance(j, TrackJob):
                continue
            mode = cfg.cfgs[j.destination].replaygain
            if mode == "off":
                continue
            res = by_album.get(j.album_id)
            if res is None:
                j.tags = rgm.strip_replaygain(j.tags)
                continue
            dcfg = cfg.cfgs[j.destination]
            if isinstance(dcfg, OpusConfig) and dcfg.codec == "opus":  # RFC 7845: R128_* gains
                j.tags = rgm.apply_r128(j.tags, mode, res.tracks.get(j.track_id), res.album)
            else:
                j.tags = rgm.apply_replaygain(j.tags, mode, res.tracks.get(j.track_id), res.album)
        warnings = [w for r in results for w in r.warnings]
        self._rg_report = {
            "albums": [r.view() for r in results],
            "warnings": warnings[:500],
        }
        self._rg = {"done": self._rg["total"], "total": self._rg["total"], "active": False}
        self._emit(run_id, force=True)

    def _remove_tmps(self) -> None:
        with self._lock:
            tmps = list(self._tmps)
            self._tmps.clear()
        for t in tmps:
            t.unlink(missing_ok=True)

    def _reg(self, p: Path) -> None:
        with self._lock:
            self._tmps.add(p)

    def _unreg(self, p: Path) -> None:
        with self._lock:
            self._tmps.discard(p)

    def _do(self, run_id: int, job: Job, cfg: RunConfig) -> None:
        if self._cancel.is_set():
            return  # left 'pending' -> marked cancelled at the end
        self._set_status(run_id, job.item_id, "running")
        with self._lock:
            self._running[job.item_id] = (job.destination, job.path, "write")
        self.bus.publish(
            "export.file",
            {"run_id": run_id, "item_id": job.item_id, "destination": job.destination,
             "path": job.path, "status": "running"},
        )
        status, message = "written", None
        wrote = False
        fp: tuple[int, int, str] | None = None
        try:
            if job.dest.exists() and cfg.policy != "overwrite":
                status, message = "skipped", "Già presente"
            elif isinstance(job, TrackJob):
                assert self.gate is not None
                with self.gate.slot(self._cancel) as got:
                    if not got:
                        raise Cancelled
                    prepared = self._export_track(job, cfg)
                    wrote = True
                    fp = hist.fingerprint(job.dest)  # the final bytes, right after the rename
                    if cfg.cfgs[job.destination].verify:
                        status, message = self._verify_track(run_id, job, cfg, prepared)
            elif isinstance(job, CoverJob):
                status, message = self._export_cover(job, cfg)
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
            elif isinstance(job, ExtraJob):
                status, message = self._export_extra(job, cfg)
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = job.fp or hist.fingerprint(job.dest)
            elif isinstance(job, PlaylistJob):
                status, message = self._export_playlist(job, cfg)
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
            else:
                status, message = self._export_manifest(job, cfg)
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
        except (Cancelled, VerifyCancelled):
            status, message = "cancelled", "Annullato"
            if wrote:
                message = "Annullato durante la verifica (file scritto, non verificato)"
        except Exception as exc:  # noqa: BLE001
            status, message = "error", f"{type(exc).__name__}: {exc}"
        finally:
            with self._lock:
                self._running.pop(job.item_id, None)
        job.fp, job.status, job.message = fp, status, message
        if fp is not None and _counts_as_exported(status, cfg.cfgs[job.destination].verify):
            self._record_history(job, cfg, status, fp)
        self._set_status(run_id, job.item_id, status, message)
        self.bus.publish(
            "export.file",
            {"run_id": run_id, "item_id": job.item_id, "destination": job.destination,
             "path": job.path, "status": status, "message": message},
        )
        self._emit(run_id)

    def _record_history(
        self, job: Job, cfg: RunConfig, status: str, fp: tuple[int, int, str]
    ) -> None:
        if cfg.hist_run_id is None:
            return
        size, mtime_ns, sha = fp
        is_track = isinstance(job, TrackJob)
        kind = (
            "track" if is_track else "cover" if isinstance(job, CoverJob)
            else "extra" if isinstance(job, ExtraJob)
            else "playlist" if isinstance(job, PlaylistJob) else "manifest"
        )
        with contextlib.suppress(Exception):  # the history must never break an export
            hist.record_file(
                self.engine, cfg.hist_run_id,
                kind=kind,
                destination=job.destination,
                dest_path=str(cfg.bases[job.destination] / job.path),
                base_path=str(cfg.bases[job.destination]),
                size=size, mtime_ns=mtime_ns, sha256=sha,
                src_rel=job.src_rel if isinstance(job, TrackJob | ExtraJob) else "",
                src_size=job.src_size if isinstance(job, TrackJob | ExtraJob) else 0,
                src_md5=hist.streaminfo_md5(job.src) if isinstance(job, TrackJob) else None,
                album_folder_rel=job.album.folder_rel, album_title=job.album.title,
                album_artist=job.album.artist,
                status="verified" if status == "verified" else "written",
            )

    def _apply_previous(
        self, run_id: int, jobs: list[Job], cfg: RunConfig
    ) -> dict[str, Any] | None:
        """Delete the selected unchanged old files whose replacement is exported; build the report."""
        if not cfg.previous:
            return None
        with self._lock:
            statuses = {i: r[4] for i, r in self._rows.items()}
        cancelled = self._cancel.is_set()
        cfg.targets.refresh()  # the new files exist now: identities (hard links, other mounts)
        items: list[dict[str, Any]] = []
        counts = {"deleted": 0, "kept": 0, "failed": 0, "gone": 0}
        removed_ids: dict[str, list[int]] = {"eliminato": [], "gone": []}
        aux_done: set[tuple[str, int, str]] = set()
        for job in jobs:
            if isinstance(job, TrackJob):
                key: tuple[str, int, str] = ("track", job.track_id, job.destination)
                ok = _counts_as_exported(statuses.get(job.item_id, ""), cfg.cfgs[job.destination].verify)
            elif isinstance(job, CoverJob):
                key = ("cover", job.album_id, job.destination)
                ok = _counts_as_exported(statuses.get(job.item_id, ""), cfg.cfgs[job.destination].verify)
            else:  # extra files and manifest of an album: judged together, handled once
                key = ("aux", job.album_id, job.destination)
                if key in aux_done:
                    continue
                aux_done.add(key)
                ok = all(
                    _counts_as_exported(statuses.get(j.item_id, ""), cfg.cfgs[j.destination].verify)
                    for j in jobs
                    if isinstance(j, ExtraJob | ManifestJob | PlaylistJob)
                    and (j.album_id, j.destination) == (job.album_id, job.destination)
                )
            for pe in cfg.previous.get(key, []):
                outcome, reason = "kept", None
                if pe.state == "missing":
                    outcome, reason = "gone", "Già rimosso"
                elif pe.state == "modified":
                    reason = "Modificato dopo l'export"
                elif pe.state == "target" or cfg.targets.hit(pe.old_path):
                    reason = "È il percorso di un file di questo export"
                elif not cfg.delete.get(pe.destination):
                    reason = "Eliminazione non richiesta"
                elif pe.old_path in cfg.exclude or f"{pe.destination}:{pe.old_path}" in cfg.exclude:
                    reason = "Escluso dalla selezione"
                elif pe.match == "md5" and not (
                    pe.old_path in cfg.include_md5 or f"{pe.destination}:{pe.old_path}" in cfg.include_md5
                ):
                    reason = "Probabile (cartella sorgente spostata): serve la conferma esplicita"
                elif not ok:
                    reason = "Il nuovo file non è stato scritto e verificato"
                elif cancelled:
                    reason = "Export annullato"
                else:
                    outcome, reason = hist.delete_previous_file(
                        pe, self.settings.allowed_roots, cfg.forbid, cfg.targets
                    )
                counts[outcome] += 1
                if outcome == "deleted":
                    removed_ids["eliminato"].append(pe.history_id)
                elif outcome == "gone":
                    removed_ids["gone"].append(pe.history_id)
                items.append({**pe.view(), "outcome": outcome, "reason": reason})
        hist.mark_removed(self.engine, removed_ids["eliminato"], f"Eliminato dall'export #{run_id}")
        hist.mark_removed(self.engine, removed_ids["gone"], "Già rimosso")
        return {
            "requested": {d: bool(cfg.delete.get(d)) for d in DESTINATIONS},
            "counts": counts,
            "items": items[:2000],
            "truncated": max(0, len(items) - 2000),
        }

    def _specs(self, refs: list[PicRef], cfg: RunConfig) -> list[PictureSpec]:
        out = []
        for r in refs:
            data = (cfg.pictures_dir / f"{r.hash}.{r.ext}").read_bytes()
            out.append(PictureSpec(data, r.mime, r.pic_type, r.description, r.hash))
        return out

    def _export_track(self, job: TrackJob, cfg: RunConfig) -> PreparedImage | None:
        """Write the file; returns the prepared MP3 cover (None for FLAC / no cover)."""
        dcfg = cfg.cfgs[job.destination]
        opts = CoverOptions(dcfg.cover_mode, dcfg.cover_max_px, dcfg.jpeg_quality)
        if job.destination == "flac":
            write_flac(
                job.src, job.dest, job.tags, self._specs(job.pictures, cfg), opts,
                register_tmp=self._reg, unregister_tmp=self._unreg, check_cancel=self._check_cancel,
            )
            return None
        specs = self._specs(job.pictures, cfg)
        front = next((s for s in specs if s.pic_type == T.FRONT_COVER), specs[0] if specs else None)
        prepared = prepare(front.data, front.mime, opts, front.cache_key) if front else None
        if job.destination == "opus":
            ocfg = cfg.cfgs["opus"]
            assert isinstance(ocfg, OpusConfig)
            write_lossy(
                job.src, job.dest, job.tags, prepared, ocfg, job.sample_rate, job.channels,
                registry=self.registry, register_tmp=self._reg, unregister_tmp=self._unreg,
                check_cancel=self._check_cancel,
            )
            return prepared
        assert cfg.encoder is not None
        write_mp3(
            job.src, job.dest, job.tags, prepared, cfg.encoder, job.sample_rate, job.channels,
            registry=self.registry, register_tmp=self._reg, unregister_tmp=self._unreg,
            check_cancel=self._check_cancel,
        )
        return prepared

    def _verify_track(
        self, run_id: int, job: TrackJob, cfg: RunConfig, prepared: PreparedImage | None
    ) -> tuple[str, str | None]:
        with self._lock:
            self._running[job.item_id] = (job.destination, job.path, "verify")
        self.bus.publish(
            "export.file",
            {"run_id": run_id, "item_id": job.item_id, "destination": job.destination,
             "path": job.path, "status": "running", "stage": "verify"},
        )
        self._emit(run_id)
        dcfg = cfg.cfgs[job.destination]
        if job.destination == "flac":
            opts = CoverOptions(dcfg.cover_mode, dcfg.cover_max_px, dcfg.jpeg_quality)
            ok, msg = verify_flac(
                job.src, job.dest, job.tags, self._specs(job.pictures, cfg), opts,
                forced=job.forced, registry=self.registry, cancel=self._cancel,
            )
        elif job.destination == "opus":
            ocfg = cfg.cfgs["opus"]
            assert isinstance(ocfg, OpusConfig)
            ok, msg = verify_lossy(
                job.duration, job.dest, job.tags, prepared, ocfg.codec,
                registry=self.registry, cancel=self._cancel,
            )
        else:
            assert cfg.encoder is not None
            ok, msg = verify_mp3(
                job.duration, job.dest, job.tags, prepared, cfg.encoder.id3_version,
                cfg.encoder.id3v1, registry=self.registry, cancel=self._cancel,
            )
        if not ok:
            return "verify_failed", msg
        return "verified", "Forzato: la sorgente non supera il controllo di integrità" if job.forced else None

    def _export_cover(self, job: CoverJob, cfg: RunConfig) -> tuple[str, str | None]:
        dcfg = cfg.cfgs[job.destination]
        opts = CoverOptions(dcfg.cover_mode, dcfg.cover_max_px, dcfg.jpeg_quality)
        data = mime = None
        specs = self._specs(job.pictures, cfg)
        if specs:
            front = next((s for s in specs if s.pic_type == T.FRONT_COVER), specs[0])
            data, mime = front.data, front.mime
        elif job.fallback_file is not None and job.fallback_file.is_file():
            data = job.fallback_file.read_bytes()
            mime = None  # unknown: prepare_cover_jpg detects the real format from the bytes
        if data is None:
            return "skipped", "Nessuna copertina disponibile"
        out = prepare_cover_jpg(data, mime or "image/jpeg", opts)
        job.dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(out)
            self._check_cancel()
            os.replace(tmp, job.dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            self._unreg(tmp)
        if dcfg.verify:
            try:
                same = job.dest.read_bytes() == out
            except OSError:
                same = False
            return ("verified", None) if same else ("verify_failed", "cover.jpg riletto diverso dall'atteso")
        return "written", None


    def _export_extra(self, job: ExtraJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Copy the file (temp + atomic replace) and verify size and sha256 against the source."""
        dcfg = cfg.cfgs[job.destination]
        try:
            st = job.src.stat()
        except OSError:
            return "error", "Il file sorgente non è più disponibile"
        if st.st_size != job.src_size or st.st_mtime_ns != job.src_mtime_ns:
            return "error", "Il file sorgente è cambiato dopo l'anteprima"
        job.dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        digest = hashlib.sha256()
        try:
            with open(job.src, "rb") as fin, open(tmp, "wb") as fout:
                while chunk := fin.read(1 << 20):
                    digest.update(chunk)
                    fout.write(chunk)
                    self._check_cancel()
            os.replace(tmp, job.dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            self._unreg(tmp)
        if not dcfg.verify:
            return "written", None
        job.fp = hist.fingerprint(job.dest)
        if job.fp[0] == job.src_size and job.fp[2] == digest.hexdigest():
            return "verified", None
        return "verify_failed", "File extra riletto diverso dalla sorgente"

    def _export_playlist(self, job: PlaylistJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Write the ``.m3u8`` only when every track of the folder is in place and verified (or
        was already there)."""
        self._check_cancel()
        dcfg = cfg.cfgs[job.destination]
        if not job.members:
            return "skipped", "Nessuna traccia da elencare"
        for m in job.members:
            there = m.status == "skipped" and m.message == "Già presente"
            if not (there or _counts_as_exported(m.status, cfg.cfgs[m.destination].verify)):
                return "skipped", "Non scritta: non tutti i file dell'album sono stati scritti e verificati"
        data = _playlist_bytes(job)
        job.dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(data)
            self._check_cancel()
            os.replace(tmp, job.dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            self._unreg(tmp)
        if dcfg.verify:
            try:
                same = job.dest.read_bytes() == data
            except OSError:
                same = False
            return ("verified", None) if same else ("verify_failed", "Playlist riletta diversa dall'attesa")
        return "written", None

    def _export_manifest(self, job: ManifestJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Write ``flacflow.json`` only when every file it describes was written in this run."""
        self._check_cancel()
        dcfg = cfg.cfgs[job.destination]
        files: list[dict[str, Any]] = []
        prefix = job.folder + "/"
        for m in job.members:
            ignorable = isinstance(m, CoverJob) and m.status == "skipped" and m.fp is None and (
                m.message or ""
            ).startswith("Nessuna copertina")
            if ignorable:
                continue
            if m.fp is None or not _counts_as_exported(m.status, cfg.cfgs[m.destination].verify):
                return "skipped", "Non scritto: non tutti i file dell'album sono stati scritti in questo export"
            kind = "track" if isinstance(m, TrackJob) else "cover" if isinstance(m, CoverJob) else "extra"
            entry: dict[str, Any] = {
                "path": m.path[len(prefix):], "kind": kind, "size": m.fp[0], "sha256": m.fp[2],
            }
            if kind == "track":
                entry["audio_md5"] = hist.streaminfo_md5(m.dest)
            files.append(entry)
        meta = job.meta
        data = ex.build_manifest(
            flacflow_version=meta["version"],
            exported_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            provider=meta["provider"],
            source=meta["source"],
            profile=meta["profile"],
            album=meta["album"],
            files=files,
            rules=meta["rules"],
        )
        job.dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(data)
            self._check_cancel()
            os.replace(tmp, job.dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            self._unreg(tmp)
        if dcfg.verify:
            try:
                same = job.dest.read_bytes() == data
            except OSError:
                same = False
            return ("verified", None) if same else ("verify_failed", f"{MANIFEST_NAME} riletto diverso dall'atteso")
        return "written", None


def _playlist_bytes(job: PlaylistJob) -> bytes:
    prefix = job.folder + "/"
    entries = []
    for i, m in enumerate(job.members):
        disc = T.leading_int(T.get_first(m.tags, "DISCNUMBER"))
        track = T.leading_int(T.get_first(m.tags, "TRACKNUMBER"))
        entries.append(pl.Entry(
            m.path[len(prefix):], m.duration,
            T.get_first(m.tags, "ARTIST") or T.get_first(m.tags, "ALBUMARTIST") or "",
            T.get_first(m.tags, "TITLE") or "", disc if disc is not None else 1,
            track if track is not None else 0, i,
        ))
    return pl.build_m3u8(entries)


def _counts_as_exported(status: str, verify_enabled: bool) -> bool:
    """``verified``; ``written`` only when verification is off for that destination."""
    return status == "verified" or (status == "written" and not verify_enabled)


PURGE_MAX_DEPTH = 16


def purge_temp_files(
    roots: list[Path],
    keep: set[Path] | None = None,
    forbid: Callable[[Path], str | None] | None = None,
) -> int:
    """Delete leftover temp files of interrupted exports under ``roots``: ``.fftmp-*`` and the
    older ``.<name>.flacflow-tmp-*`` pattern. Paths in ``keep`` (active run) are never touched.

    The walk is bounded (depth, no symlinks followed, roots nested in another root visited once)
    and never descends into a directory ``forbid`` rejects (the source / config folders reached
    through a mount alias)."""
    n = 0
    keep = {k.resolve() for k in keep or ()}
    resolved = [r.resolve() for r in roots]
    seen_roots: list[Path] = []
    for root in resolved:
        if not root.is_dir() or any(root == r or root.is_relative_to(r) for r in seen_roots):
            continue
        seen_roots.append(root)
        base_depth = len(root.parts)
        for cur, dirs, files in os.walk(root, followlinks=False):
            cp = Path(cur)
            if len(cp.parts) - base_depth >= PURGE_MAX_DEPTH:
                dirs[:] = []
            if forbid is not None:
                dirs[:] = [d for d in dirs if forbid(cp / d) is None]
                if forbid(cp) is not None:
                    continue
            for name in files:
                if not (name.startswith(TMP_MARK) or (name.startswith(".") and LEGACY_TMP_MARK in name)):
                    continue
                p = cp / name
                if p.is_file() and not p.is_symlink() and p.resolve() not in keep:
                    try:
                        p.unlink()
                        n += 1
                    except OSError:
                        pass
    return n
