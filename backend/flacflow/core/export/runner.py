"""Background export job: thread pool + subprocess encoders, SSE events, cancel, DB report."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import posixpath
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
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
from ...i18n import LocalizedError, Msg, code_of, error_msg
from ...settings import Settings
from .. import history as hist
from .. import overlay, sources
from .. import replaygain as rgm
from .. import tags as T
from ..events import EventBus
from ..paths import UnsafePathError, resolve_inside, split_staged_rel
from ..procgate import ProcessGate
from ..providers import load_book
from ..summary import album_summary, effective_disc
from . import checksums as cks
from . import destinations as dst
from . import diagnostics
from . import extras as ex
from . import playlists as pl
from .artist_tags import destination_tags
from .flac_lite import decide as lite_decide
from .flac_lite import write_flac_lite
from .flac_writer import (
    Cancelled,
    PictureSpec,
    decoded_pcm_md5,
    is_temp_name,
    tmp_path_for,
    write_flac,
)
from .images import PreparedImage, prepare, prepare_cover_jpg
from .lossy_copy import strip_gain_tags, write_lossy_copy
from .lossy_encoder import alac_decision, write_lossy
from .lrc import lrc_bytes
from .mp3_encoder import ProcessRegistry, write_mp3
from .planner import ExportPlan
from .profiles import (
    MANIFEST_NAME,
    DestinationConfig,
    FlacConfig,
    FlacLiteConfig,
    OpusConfig,
    get_intl_format,
    load_configs,
)
from .publication import ensure_export_parent, publish, recovery_write
from .recovery import Recovery
from .targets import read_image
from .verify import (
    VerifyCancelled,
    verify_alac,
    verify_flac,
    verify_flac_lite,
    verify_lossy,
    verify_lossy_copy,
    verify_mp3,
)

TERMINAL = ("written", "verified", "verify_failed", "skipped", "error", "cancelled")


class ExportBusy(LocalizedError):
    pass


class ExportError(LocalizedError):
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
    bit_depth: int = 0
    lossy: bool = False  # a lossy source copied as it is, never re-encoded (DESIGN 18.15)
    codec: str = ""  # of that lossy source: mp3 | aac | opus
    filled_md5: int = 0  # set by the worker when the missing STREAMINFO MD5 was computed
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
    expected_artwork: dict[str, Any] | None = None
    projected: bool = False
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


@dataclass
class ExtraJob:
    """A file copied next to the album (DESIGN 13.7)."""

    item_id: int
    album_id: int
    destination: str
    src: Path | None
    dest: Path
    path: str
    src_rel: str
    src_size: int
    src_mtime_ns: int
    album: AlbumRef = field(default_factory=AlbumRef)
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None
    notes: dict[str, str] | None = None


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


@dataclass
class LrcJob:
    """``<track stem>.lrc`` beside one track, written once that track is in place (DESIGN 18.1)."""

    item_id: int
    album_id: int
    destination: str
    dest: Path
    path: str
    track_id: int
    data: bytes  # the synced lyrics, taken from the overlay when the run starts
    member: TrackJob | None = None
    album: AlbumRef = field(default_factory=AlbumRef)
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


@dataclass
class ChecksumJob:
    """``<album folder>.ffp`` / ``.md5``, written once the album folder's tracks are in place and
    verified (DESIGN 17.9)."""

    item_id: int
    album_id: int
    destination: str
    dest: Path
    path: str
    folder: str  # relative to the base path
    fmt: str  # ffp | md5
    members: list[TrackJob] = field(default_factory=list)
    album: AlbumRef = field(default_factory=AlbumRef)
    fp: tuple[int, int, str] | None = None
    status: str = ""
    message: str | None = None


Job = TrackJob | CoverJob | ExtraJob | ManifestJob | PlaylistJob | ChecksumJob | LrcJob


@dataclass
class RunConfig:
    policy: str
    cfgs: dict[str, DestinationConfig]
    encoder: EncoderProfile | None
    pictures_dir: Path
    max_workers: int
    hist_run_id: int | None = None
    bases: dict[str, Path] = field(default_factory=dict)  # destination -> effective base path
    forbid: Callable[[Path], str | None] | None = None  # "never write/delete here" guard
    # ReplayGain stage (DESIGN 12.3): per album the tracks to measure; empty when the option is off
    rg_albums: list[rgm.AlbumRequest] = field(default_factory=list)
    recovering: bool = False
    separate_albums: bool = False
    existing_signatures: dict[str, str] = field(default_factory=dict)
    writers: diagnostics.Writers = field(default_factory=diagnostics.Writers)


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
    # set once the run row is final: the thread only sends events, notifications and the media hook
    _finalizing: threading.Event = field(default_factory=threading.Event)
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
    _md5_filled: int = 0
    # notification hook ``(event, data)``; must never raise into the export
    on_event: Callable[[str, dict[str, Any]], None] | None = None
    # media server hook (DESIGN 14.9): called once, after a finished run, with the folders written;
    # it must return at once (the scans run in their own threads)
    on_done: Callable[[int, str, dict[str, list[str]]], None] | None = None
    # scripts hook (DESIGN 17.10): called once with ``(run_id, automatic)`` at the same moment; the
    # scripts run in their own thread and never delay or fail the run
    on_hooks: Callable[[int, bool], None] | None = None
    _automatic: bool = False

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = ProcessGate(self.settings.max_encoders)

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        t = self._thread
        if t is None or not t.is_alive():
            return False
        if self._finalizing.is_set():
            # the run is already closed; its tail (events, notifications, media hook) is short
            t.join(timeout=5)
        return t.is_alive()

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
                run.error = Msg("export.interrupted_restart")
                s.add(run)
                for it in s.exec(
                    select(ExportItem).where(ExportItem.run_id == run.id)
                ).all():
                    if it.status in ("pending", "running"):
                        it.status = "cancelled"
                        it.message = Msg("export.item_interrupted")
                        s.add(it)
            s.commit()
        for name in interrupted:
            self._notify("export_failed", {"status": "interrupted", "profile_name": name,
                                           "error": Msg("export.interrupted_restart")})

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
                Msg("export.item_error", path=i.path, message=i.message) if i.message else i.path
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
        recovery: Recovery | None = None,
    ) -> ExportRun:
        # the check and the thread start are one critical section: two parallel POSTs cannot
        # both pass ``is_running()``
        with self._start_lock:
            if self.is_running():
                raise ExportBusy(Msg("export.busy"))
            return self._start(session, ws, plan, profile, policy, encoder, recovery)

    def _start(
        self,
        session: Session,
        ws: Workspace,
        plan: ExportPlan,
        profile: ExportProfile,
        policy: str,
        encoder: EncoderProfile | None,
        recovery: Recovery | None = None,
    ) -> ExportRun:
        cfgs = load_configs(profile)
        intl_format = get_intl_format(session)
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
            recovery_inputs={"profile_id": profile.id, "album_ids": plan.album_ids,
                             "force_tracks": sorted({i.track_id for i in plan.items if i.forced}),
                             "album_folder_suffixes": plan.album_folder_suffixes,
                             "signature": plan.recovery_signature},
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
                    lossy_tags(t, cfgs[it.destination], intl_format, encoder.id3_version if encoder else "2.4"),
                    refs(t),
                    t.sample_rate,
                    t.channels,
                    t.duration,
                    it.forced,
                    t.rel_path,
                    row.src_size or t.size,
                    album_refs[it.album_id],
                    it.track_id,
                    t.bit_depth,
                    lossy=t.lossy,
                    codec=t.codec or "",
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
                row.message = Msg("export.cover_shared")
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
                    expected_artwork=c.artwork,
                    projected=bool(cfgs[c.destination].usb or cfgs[c.destination].folder_cover),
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
                verify_enabled=bool(e.notes) or cfgs[e.destination].verify,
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
                    album_refs[e.album_id], notes=e.notes,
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
        track_jobs = {(j.track_id, j.destination): j for j in jobs if isinstance(j, TrackJob)}
        for li in plan.lrcs:
            name = plan.albums.get(li.album_id, "")
            row = ExportItem(
                run_id=run.id,  # type: ignore[arg-type]
                album_id=li.album_id,
                album_name=name,
                track_id=None,
                kind="lrc",
                destination=li.destination,
                path=li.path,
                base_path=str(plan.bases[li.destination]),
                verify_enabled=cfgs[li.destination].verify,
            )
            session.add(row)
            session.flush()
            jobs.append(
                LrcJob(
                    row.id,  # type: ignore[arg-type]
                    li.album_id,
                    li.destination,
                    resolve_inside(plan.bases[li.destination], li.path),
                    li.path,
                    li.track_id,
                    lrc_bytes(tracks[li.track_id].current_tags),
                    track_jobs.get((li.track_id, li.destination)),
                    album_refs[li.album_id],
                )
            )
            rows[row.id] = (li.album_id, name, li.destination, "lrc", "pending")  # type: ignore[index]
        for ci in plan.checksums:
            name = plan.albums.get(ci.album_id, "")
            row = ExportItem(
                run_id=run.id,  # type: ignore[arg-type]
                album_id=ci.album_id,
                album_name=name,
                track_id=None,
                kind="checksum",
                destination=ci.destination,
                path=ci.path,
                base_path=str(plan.bases[ci.destination]),
                verify_enabled=cfgs[ci.destination].verify,
            )
            session.add(row)
            session.flush()
            prefix = ci.folder + "/"
            jobs.append(
                ChecksumJob(
                    row.id,  # type: ignore[arg-type]
                    ci.album_id,
                    ci.destination,
                    resolve_inside(plan.bases[ci.destination], ci.path),
                    ci.path,
                    ci.folder,
                    ci.fmt,
                    [
                        j for j in jobs
                        if isinstance(j, TrackJob) and j.album_id == ci.album_id
                        and j.destination == ci.destination and j.path.startswith(prefix)
                    ],
                    album_refs[ci.album_id],
                )
            )
            rows[row.id] = (ci.album_id, name, ci.destination, "checksum", "pending")  # type: ignore[index]
        if recovery is not None:
            pending = []
            for job in jobs:
                key = (job.destination, job.path)
                fp = recovery.confirmed.get(key)
                if (recovery.retry is None and fp is None) or self._should_retry(job, recovery):
                    if recovery.retry is not None:
                        # Keep the final filename unresolved so a symlink arriving after planning
                        # occupies the destination and cannot redirect publication.
                        relative = Path(job.path)
                        parent = resolve_inside(plan.bases[job.destination], relative.parent.as_posix())
                        job.dest = parent / relative.name
                    pending.append(job)
                    continue
                # Accessory jobs retain references to these members and can use their checked hashes.
                if fp is not None:
                    job.fp = fp
                    job.status = "verified" if cfgs[job.destination].verify else "written"
                elif key in recovery.kept:
                    job.status, job.message = "skipped", recovery.kept[key]
                row = session.get(ExportItem, job.item_id)
                assert row is not None
                row.status = "skipped"
                row.message = Msg("export.recovery_kept") if fp else job.message or Msg("export.retry_untouched")
                if key in recovery.previously_verified:
                    row.message = Msg("export.previously_verified")
                elif key in recovery.previously_written:
                    row.message = Msg("export.previously_written")
                row.source_sha256 = recovery.sources.get(key)
                row.output_sha256 = fp[2] if fp else recovery.expected.get(key)
                rows[job.item_id] = (*rows[job.item_id][:4], "skipped")
                session.add(row)
            jobs = pending
        session.commit()
        session.refresh(run)

        cfg = RunConfig(
            policy, cfgs, encoder, self.settings.pictures_dir, max(1, self.settings.max_encoders),
            hist_run_id, dict(plan.bases), dst.Guard(self.settings, sources.guard_dir(self.settings, ws)).dir_problem,
        )
        cfg.recovering = recovery is not None
        if policy == "overwrite" and not cfg.recovering:
            cfg.existing_signatures = plan.existing_signatures
        # A shared directory can contain a cover used by multiple albums.
        owners: dict[str, set[int]] = defaultdict(set)
        for job in jobs:
            owners[str(job.dest.parent).casefold()].add(job.album_id)
        cfg.separate_albums = all(len(ids) == 1 for ids in owners.values())
        cfg.rg_albums = self._rg_requests(jobs, cfg, by_album_tracks, album_refs)
        with self._lock:
            self._rows = rows
            self._running = {}
            self._run_id = run.id
            self._started = time.monotonic()
        self._cancel.clear()
        self._finalizing.clear()
        self._automatic = bool(ws.automatic)
        self._rg = None
        self._rg_report = None
        self._md5_filled = 0
        self._thread = threading.Thread(
            target=self._run, args=(run.id, jobs, cfg), name="export-run", daemon=True
        )
        self._thread.start()
        self.bus.publish("export.started", {"run_id": run.id})
        return run

    @staticmethod
    def _should_retry(job: Job, recovery: Recovery) -> bool:
        retry = recovery.retry
        if retry is None:
            return False
        key = (job.destination, job.path)
        if key in retry:
            return True
        if key not in recovery.deferred:
            return False
        if isinstance(job, LrcJob):
            members = [job.member] if job.member is not None else []
        elif isinstance(job, ManifestJob | PlaylistJob | ChecksumJob):
            members = job.members
        else:
            return False
        return any((member.destination, member.path) in retry for member in members)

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
        z = split_staged_rel(album.folder_rel)
        source: dict[str, Any] = (
            {"kind": "zip", "path": z[1].strip("/"), "zip": z[0]} if z
            else {"kind": "folder", "path": album.folder_rel}
        )
        if z and z[0].lower().endswith(".cue"):
            source = {"kind": "cue", "path": z[0]}
        conv = [t for t in tracks if t.src_format]
        if conv:  # other lossless / DSD sources (DESIGN 17.2): what the files were and what was done
            kinds = ["dsd→pcm" if (t.conversion or {}).get("kind") == "dsd" else "pcm→flac" for t in conv]
            source["format"] = sorted({t.src_format or "FLAC" for t in tracks})
            source["conversion"] = sorted(set(kinds))
            dsd = [t.conversion for t in conv if (t.conversion or {}).get("kind") == "dsd"]
            if dsd:
                source["dsd_rate_hz"] = sorted({c["out_rate"] for c in dsd if c})  # type: ignore[index]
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
            if not isinstance(j, TrackJob) or j.lossy:  # a lossy copy keeps the gain tags it has: nothing is measured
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
        self, run_id: int, item_id: int, status: str, message: str | None = None,
        sha256: str | None = None, source_sha256: str | None = None,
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
                it.output_sha256 = sha256
                it.source_sha256 = source_sha256
                s.add(it)
                s.commit()

    def _emit(self, run_id: int, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("export.progress", {"run_id": run_id, **self.snapshot()})

    def _run(self, run_id: int, jobs: list[Job], cfg: RunConfig) -> None:
        error: str | None = None
        try:
            if cfg.rg_albums:
                self._replaygain_stage(run_id, jobs, cfg)
            # Planning appends covers after all tracks. Queue them with their album
            # so earlier albums can finish while later tracks are still encoding.
            by_album: dict[int, list[Job]] = defaultdict(list)
            extras: list[Job] = []
            for job in jobs:
                if isinstance(job, TrackJob | CoverJob):
                    by_album[job.album_id].append(job)
                elif isinstance(job, ExtraJob):
                    extras.append(job)
            ordered = [job for group in by_album.values() for job in group]
            ordered.extend(extras)
            with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
                list(pool.map(lambda j: self._do(run_id, j, cfg), ordered))
            for j in jobs:
                if isinstance(j, ManifestJob | PlaylistJob | LrcJob):
                    self._do(run_id, j, cfg)
            for j in jobs:  # the checksum files last: they describe the files as they are now
                if isinstance(j, ChecksumJob):
                    self._do(run_id, j, cfg)
        except Cancelled:
            pass  # cancelled during the ReplayGain stage: everything is still pending
        except Exception as exc:  # noqa: BLE001 - never leave the run in 'running'
            error = Msg("export.exception", type=type(exc).__name__, error=error_msg(exc))
        finally:
            self._rg = None
            cancelled = self._cancel.is_set()
            with self._lock:
                pending = [i for i, r in self._rows.items() if r[4] in ("pending", "running")]
            for item_id in pending:
                self._set_status(run_id, item_id, "cancelled", Msg("export.item_cancelled"))
            self._remove_tmps()
            with Session(self.engine) as s:
                run = s.get(ExportRun, run_id)
                if run is not None:
                    run.status = "error" if error else ("cancelled" if cancelled else "done")
                    run.error = error
                    run.finished_at = utcnow()
                    run.replaygain_report = self._rg_report
                    run.md5_filled = self._md5_filled
                    s.add(run)
                    s.commit()
            self._finalizing.set()
            if cfg.hist_run_id is not None:
                hist.finish_run(self.engine, cfg.hist_run_id)
            self._emit(run_id, force=True)
            self.bus.publish("export.finished", {"run_id": run_id})
            self._notify_finished(
                run_id, "error" if error else ("cancelled" if cancelled else "done"), error
            )
            if not error and not cancelled:
                self._media_hook(run_id)
                self._scripts_hook(run_id)

    def _media_hook(self, run_id: int) -> None:
        """Hand the album folders written by a finished run to the media server scanner."""
        if self.on_done is None:
            return
        with contextlib.suppress(Exception):  # never disturbs the run, which is already closed
            with Session(self.engine) as s:
                run = s.get(ExportRun, run_id)
                name = run.profile_name if run is not None else ""
                items = s.exec(
                    select(ExportItem).where(
                        ExportItem.run_id == run_id, ExportItem.kind == "track",
                        col(ExportItem.status).in_(("verified", "written")),
                    )
                ).all()
            self.on_done(run_id, name, album_folders(items))

    def _scripts_hook(self, run_id: int) -> None:
        """Hand the finished run to the command-after-export runner (DESIGN 17.10)."""
        if self.on_hooks is None:
            return
        with contextlib.suppress(Exception):  # never disturbs the run, which is already closed
            self.on_hooks(run_id, self._automatic)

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
            if not isinstance(j, TrackJob) or j.lossy:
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

    @staticmethod
    def _source_stamp(path: Path) -> tuple[int, ...]:
        st = path.stat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns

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
        # All verified overwrites, including sidecars, target a private sibling until reread.
        original = job
        verify = cfg.cfgs[job.destination].verify or (isinstance(job, ExtraJob) and job.notes is not None)
        staged = cfg.policy == "overwrite" and verify and not cfg.recovering
        if staged:
            job = replace(original, dest=tmp_path_for(original.dest))
            self._reg(job.dest)
        from .. import activity

        batch = f"export-{run_id}" + (f"-{original.album_id}" if cfg.separate_albums else "")
        approved = cfg.existing_signatures.get(str(original.dest))
        capture = activity.publication.set((self.engine, self.settings, batch, original.dest, approved))
        publication = recovery_write.set(approved is None)
        source_sha256 = None
        skipped_sha256 = None
        op = diagnostics.Operation(run_id, job.item_id, job.destination, original.dest, cfg.writers)
        token = diagnostics.current.set(op)
        try:
            if isinstance(job, TrackJob):
                stamp = self._source_stamp(job.src)
                source_sha256 = self._digest_file(job.src)
            op.phase = "destination"
            if cfg.recovering and os.path.lexists(job.dest):
                raise ExportError(Msg("export.recovery_arrived"))
            if os.path.lexists(job.dest) and cfg.policy != "overwrite":
                status, message = "skipped", Msg("export.already_present")
                if isinstance(job, TrackJob) and job.destination == "flac" and not job.lossy and not job.forced:
                    skipped_sha256 = self._checked_skip(job, cfg)
            elif isinstance(job, TrackJob):
                assert self.gate is not None
                with self.gate.slot(self._cancel) as got:
                    if not got:
                        raise Cancelled
                    with op.writing("write"):
                        prepared = self._export_track(job, cfg)
                    op.phase = "fingerprint"
                    wrote = not staged
                    fp = hist.fingerprint(job.dest)
                    if cfg.cfgs[job.destination].verify:
                        op.phase = "verify"
                        status, message = self._verify_track(run_id, job, cfg, prepared)
                    if job.filled_md5:
                        with self._lock:
                            self._md5_filled += 1
                        if message is None and status in ("written", "verified"):
                            message = Msg("export.md5_filled")
            elif isinstance(job, CoverJob):
                with op.writing("cover"):
                    status, message = self._export_cover(job, cfg)
                op.phase = "fingerprint"
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
            elif isinstance(job, ExtraJob):
                with op.writing("extra"):
                    status, message = self._export_extra(job, cfg)
                op.phase = "fingerprint"
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = job.fp or hist.fingerprint(job.dest)
            elif isinstance(job, ChecksumJob):
                with op.writing("checksum"):
                    status, message = self._export_checksum(job, cfg)
                op.phase = "fingerprint"
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
            elif isinstance(job, LrcJob):
                with op.writing("lrc"):
                    status, message = self._export_lrc(job, cfg)
                op.phase = "fingerprint"
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
            elif isinstance(job, PlaylistJob):
                with op.writing("playlist"):
                    status, message = self._export_playlist(job, cfg)
                op.phase = "fingerprint"
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
            else:
                with op.writing("manifest"):
                    status, message = self._export_manifest(job, cfg)
                op.phase = "fingerprint"
                wrote = status in ("written", "verified", "verify_failed")
                if status in ("written", "verified"):
                    fp = hist.fingerprint(job.dest)
            op.phase = "source_recheck"
            if isinstance(job, TrackJob) and self._source_stamp(job.src) != stamp:
                raise ExportError(Msg("export.src_changed_preview"))
            if staged and status == "verified":
                self._check_cancel()
                with op.writing("publish"):
                    publish(job.dest, original.dest)
        except FileExistsError as exc:
            if cfg.policy == "overwrite" and not cfg.recovering:
                status, message = "error", Msg("export.plan_changed")
            elif not cfg.recovering and os.path.lexists(job.dest):
                status, message = "skipped", Msg("export.already_present")
            else:
                status, message = "error", Msg("export.exception", type=type(exc).__name__, error=error_msg(exc))
        except (Cancelled, VerifyCancelled):
            status, message = "cancelled", Msg("export.item_cancelled")
            if wrote and not staged:
                message = Msg("export.verify_cancelled")
        except Exception as exc:  # noqa: BLE001
            diagnostics.report(exc)
            status, message = "error", Msg("export.exception", type=type(exc).__name__, error=error_msg(exc))
        finally:
            diagnostics.current.reset(token)
            activity.publication.reset(capture)
            recovery_write.reset(publication)
            if staged:
                with contextlib.suppress(OSError):
                    job.dest.unlink(missing_ok=True)
                self._unreg(job.dest)
                if isinstance(original, TrackJob) and isinstance(job, TrackJob):
                    original.filled_md5 = job.filled_md5
                job = original
            with self._lock:
                self._running.pop(job.item_id, None)
        job.fp, job.status, job.message = fp, status, message
        if fp is not None and _counts_as_exported(status, cfg.cfgs[job.destination].verify):
            self._record_history(job, cfg, status, fp)
        self._set_status(run_id, job.item_id, status, message,
                         fp[2] if fp and status in ("written", "verified") else skipped_sha256, source_sha256)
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
            else "playlist" if isinstance(job, PlaylistJob)
            else "lrc" if isinstance(job, LrcJob)
            else "checksum" if isinstance(job, ChecksumJob) else "manifest"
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

    def _specs(self, refs: list[PicRef], cfg: RunConfig, *, projected: bool = False) -> list[PictureSpec]:
        out = []
        for r in refs:
            path = cfg.pictures_dir / f"{r.hash}.{r.ext}"
            data = read_image(path, r.hash) if projected else path.read_bytes()
            out.append(PictureSpec(data, r.mime, r.pic_type, r.description, r.hash))
        return out

    def _digest_file(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                self._check_cancel()
                digest.update(chunk)
        return digest.hexdigest()

    def _checked_skip(self, job: TrackJob, cfg: RunConfig) -> str | None:
        """Bind cleanup to a copy matching the actual export tags and embedded pictures."""
        from .verify import _verify_flac_meta

        try:
            stamp = self._source_stamp(job.dest)
            opts = cfg.cfgs[job.destination].embedded_options()
            matches, _ = _verify_flac_meta(job.dest, job.tags, self._specs(job.pictures, cfg), opts)
            if matches:
                digest = self._digest_file(job.dest)
                if self._source_stamp(job.dest) == stamp:
                    return digest
        except Cancelled:
            raise
        except Exception:  # noqa: BLE001 - an unreadable skipped file cannot justify deletion
            return None
        return None

    def _export_track(self, job: TrackJob, cfg: RunConfig) -> PreparedImage | None:
        """Write the file; returns the prepared MP3 cover (None for FLAC / no cover)."""
        dcfg = cfg.cfgs[job.destination]
        opts = dcfg.embedded_options()
        def filled(md5: int) -> None:
            job.filled_md5 = md5

        specs = self._specs(job.pictures, cfg, projected=dcfg.usb is not None)
        if job.lossy:  # copied as it is: only the tags and the cover are written (DESIGN 18.15)
            front = next((s for s in specs if s.pic_type == T.FRONT_COVER), specs[0] if specs else None)
            prepared = prepare(front.data, front.mime, opts, front.cache_key) if front else None
            enc = cfg.encoder if job.codec == "mp3" else None
            write_lossy_copy(
                job.src, job.dest, job.tags, prepared, job.codec,
                id3_version=enc.id3_version if enc else "2.4", id3v1=enc.id3v1 if enc else False,
                register_tmp=self._reg, unregister_tmp=self._unreg, check_cancel=self._check_cancel,
            )
            return prepared
        if job.destination == "flac":
            fcfg = cfg.cfgs["flac"]
            assert isinstance(fcfg, FlacConfig)
            write_flac(
                job.src, job.dest, job.tags, specs, opts,
                register_tmp=self._reg, unregister_tmp=self._unreg, check_cancel=self._check_cancel,
                fill_md5=fcfg.fill_md5 and not job.forced, registry=self.registry, on_filled=filled,
            )
            return None
        if job.destination == "flac_lite":
            lcfg = cfg.cfgs["flac_lite"]
            assert isinstance(lcfg, FlacLiteConfig)
            if job.forced:  # a source known to be corrupt is never re-encoded just for its MD5
                lcfg = lcfg.model_copy(update={"fill_md5": False})
            write_flac_lite(
                job.src, job.dest, job.tags, specs, opts, lcfg,
                job.sample_rate, job.bit_depth, registry=self.registry,
                register_tmp=self._reg, unregister_tmp=self._unreg, check_cancel=self._check_cancel,
                on_filled=filled,
            )
            return None
        front = next((s for s in specs if s.pic_type == T.FRONT_COVER), specs[0] if specs else None)
        prepared = prepare(front.data, front.mime, opts, front.cache_key) if front else None
        if job.destination == "opus":
            ocfg = cfg.cfgs["opus"]
            assert isinstance(ocfg, OpusConfig)
            write_lossy(
                job.src, job.dest, job.tags, prepared, ocfg, job.sample_rate, job.channels,
                registry=self.registry, register_tmp=self._reg, unregister_tmp=self._unreg,
                check_cancel=self._check_cancel, bit_depth=job.bit_depth,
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
        if job.lossy:
            enc = cfg.encoder if job.codec == "mp3" else None
            ok, msg = verify_lossy_copy(
                job.src, job.dest, job.tags, prepared, job.codec,
                id3_version=enc.id3_version if enc else "2.4", id3v1=enc.id3v1 if enc else False,
                registry=self.registry, cancel=self._cancel,
            )
        elif job.destination == "flac":
            opts = dcfg.embedded_options()
            ok, msg = verify_flac(
                job.src, job.dest, job.tags, self._specs(job.pictures, cfg), opts,
                forced=job.forced, registry=self.registry, cancel=self._cancel,
                filled_md5=job.filled_md5,
            )
        elif job.destination == "flac_lite":
            lcfg = cfg.cfgs["flac_lite"]
            assert isinstance(lcfg, FlacLiteConfig)
            opts = dcfg.embedded_options()
            ok, msg = verify_flac_lite(
                job.src, job.dest, job.tags, self._specs(job.pictures, cfg), opts,
                lite_decide(lcfg, job.sample_rate, job.bit_depth), job.duration, job.channels,
                forced=job.forced, registry=self.registry, cancel=self._cancel,
                filled_md5=job.filled_md5,
            )
        elif job.destination == "opus":
            ocfg = cfg.cfgs["opus"]
            assert isinstance(ocfg, OpusConfig)
            if ocfg.codec == "alac":
                ok, msg = verify_alac(
                    job.src, job.dest, job.tags, prepared,
                    alac_decision(ocfg, job.sample_rate, job.bit_depth), job.duration, job.channels,
                    forced=job.forced, registry=self.registry, cancel=self._cancel,
                )
            else:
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
        return "verified", Msg("export.forced_integrity") if job.forced else None

    def _export_cover(self, job: CoverJob, cfg: RunConfig) -> tuple[str, str | None]:
        dcfg = cfg.cfgs[job.destination]
        opts = dcfg.folder_options()
        data = mime = None
        specs = self._specs(job.pictures, cfg, projected=job.projected)
        if specs:
            front = next((s for s in specs if s.pic_type == T.FRONT_COVER), specs[0])
            data, mime = front.data, front.mime
        elif job.fallback_file is not None and job.fallback_file.is_file():
            data = read_image(job.fallback_file) if job.projected else job.fallback_file.read_bytes()
            mime = None  # unknown: prepare_cover_jpg detects the real format from the bytes
        if data is None:
            if job.expected_artwork is not None:
                return "verify_failed", Msg("export.cover_reread_differs")
            return "skipped", Msg("export.no_cover")
        out = prepare_cover_jpg(data, mime or "image/jpeg", opts)
        if job.projected and (not job.expected_artwork or job.expected_artwork["sha256"] != hashlib.sha256(out).hexdigest()):
            return "verify_failed", Msg("export.cover_reread_differs")
        ensure_export_parent(job.dest, self._check_cancel)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(out)
            self._check_cancel()
            publish(tmp, job.dest)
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
            return ("verified", None) if same else ("verify_failed", Msg("export.cover_reread_differs"))
        return "written", None


    def _export_extra(self, job: ExtraJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Copy the file (temp + atomic replace) and verify size and sha256 against the source."""
        dcfg = cfg.cfgs[job.destination]
        if job.notes is None:
            assert job.src is not None
            try:
                st = job.src.stat()
            except OSError:
                return "error", Msg("plan.source_missing")
            if st.st_size != job.src_size or st.st_mtime_ns != job.src_mtime_ns:
                return "error", Msg("export.src_changed_preview")
        ensure_export_parent(job.dest, self._check_cancel)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        digest = hashlib.sha256()
        try:
            if job.notes is None:
                assert job.src is not None
                stream = job.src.open("rb")
            else:
                stream = io.BytesIO(job.notes["text"].encode())
            with stream as fin, open(tmp, "xb") as fout:
                while chunk := fin.read(1 << 20):
                    digest.update(chunk)
                    fout.write(chunk)
                    self._check_cancel()
            publish(tmp, job.dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            self._unreg(tmp)
        if not dcfg.verify and not job.notes:
            return "written", None
        job.fp = hist.fingerprint(job.dest)
        if job.fp[0] == job.src_size and job.fp[2] == digest.hexdigest():
            return "verified", None
        return "verify_failed", Msg("export.extra_reread_differs")

    def _export_playlist(self, job: PlaylistJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Write the ``.m3u8`` only when every track of the folder is in place and verified (or
        was already there)."""
        self._check_cancel()
        dcfg = cfg.cfgs[job.destination]
        if not job.members:
            return "skipped", Msg("export.no_tracks_playlist")
        for m in job.members:
            there = m.status == "skipped" and code_of(m.message) == "export.already_present"
            if not (there or _counts_as_exported(m.status, cfg.cfgs[m.destination].verify)):
                return "skipped", Msg("export.playlist_not_written")
        data = _playlist_bytes(job)
        ensure_export_parent(job.dest, self._check_cancel)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(data)
            self._check_cancel()
            publish(tmp, job.dest)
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
            return ("verified", None) if same else ("verify_failed", Msg("export.playlist_reread_differs"))
        return "written", None

    def _export_lrc(self, job: LrcJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Write the ``.lrc`` only when its track is in place and verified (or was already there)."""
        self._check_cancel()
        dcfg = cfg.cfgs[job.destination]
        m = job.member
        if m is None:
            return "skipped", Msg("export.lrc_not_written")
        there = m.status == "skipped" and code_of(m.message) == "export.already_present"
        if not (there or _counts_as_exported(m.status, cfg.cfgs[m.destination].verify)):
            return "skipped", Msg("export.lrc_not_written")
        data = job.data
        ensure_export_parent(job.dest, self._check_cancel)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(data)
            self._check_cancel()
            publish(tmp, job.dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            self._unreg(tmp)
        if dcfg.verify:
            try:
                same = hashlib.sha256(job.dest.read_bytes()).digest() == hashlib.sha256(data).digest()
            except OSError:
                same = False
            return ("verified", None) if same else ("verify_failed", Msg("export.lrc_reread_differs"))
        return "written", None

    def _export_checksum(self, job: ChecksumJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Write the ``.ffp`` / ``.md5`` once every track of the folder is in place and verified (or
        was already there). Values are read from the files as they are on disk now."""
        self._check_cancel()
        dcfg = cfg.cfgs[job.destination]
        if not job.members:
            return "skipped", Msg("export.no_tracks_checksum")
        for m in job.members:
            there = m.status == "skipped" and code_of(m.message) == "export.already_present"
            if not (there or _counts_as_exported(m.status, cfg.cfgs[m.destination].verify)):
                return "skipped", Msg("export.checksum_not_written")
        prefix = job.folder + "/"
        entries: list[tuple[str, str]] = []
        for m in job.members:
            self._check_cancel()
            if job.fmt == "ffp":
                md5 = hist.streaminfo_md5(m.dest)
                if md5 is None:  # no MD5 in the file (a forced track): the audio's own, computed now
                    md5 = f"{decoded_pcm_md5(m.dest, self.registry, self._check_cancel):032x}"
            else:
                md5 = cks.file_md5(m.dest, self._check_cancel)
            entries.append((m.path[len(prefix):], md5))
        data = cks.build_ffp(entries) if job.fmt == "ffp" else cks.build_md5(entries)
        ensure_export_parent(job.dest, self._check_cancel)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(data)
            self._check_cancel()
            publish(tmp, job.dest)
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
            return ("verified", None) if same else ("verify_failed", Msg("export.checksum_reread_differs"))
        return "written", None

    def _export_manifest(self, job: ManifestJob, cfg: RunConfig) -> tuple[str, str | None]:
        """Write ``flacflow.json`` only when every file it describes was written in this run."""
        self._check_cancel()
        dcfg = cfg.cfgs[job.destination]
        files: list[dict[str, Any]] = []
        prefix = job.folder + "/"
        for m in job.members:
            ignorable = (
                isinstance(m, CoverJob) and m.status == "skipped" and m.fp is None
                and code_of(m.message) == "export.no_cover"
            )
            if ignorable:
                continue
            if m.fp is None or not _counts_as_exported(m.status, cfg.cfgs[m.destination].verify):
                return "skipped", Msg("export.manifest_not_written")
            kind = "track" if isinstance(m, TrackJob) else "cover" if isinstance(m, CoverJob) else "extra"
            entry: dict[str, Any] = {
                "path": m.path[len(prefix):], "kind": kind, "size": m.fp[0], "sha256": m.fp[2],
            }
            if kind == "track":
                entry["audio_md5"] = hist.streaminfo_md5(m.dest)
            if isinstance(m, ExtraJob) and m.notes:
                entry["liner_notes"] = {"source": m.notes["source"], "saved_at": m.notes["revision"]}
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
        ensure_export_parent(job.dest, self._check_cancel)
        tmp = tmp_path_for(job.dest)
        self._reg(tmp)
        try:
            tmp.write_bytes(data)
            self._check_cancel()
            publish(tmp, job.dest)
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
            return ("verified", None) if same else ("verify_failed", Msg("export.manifest_reread_differs", name=MANIFEST_NAME))
        return "written", None


def lossy_tags(t: Track, cfg: DestinationConfig, intl_format: str, id3_version: str = "2.4") -> T.Tags:
    """Prepare the overlay for the destination. A lossy copy keeps source gain when ReplayGain is enabled."""
    tags = destination_tags(t.current_tags, cfg, intl_format, id3_version)
    return strip_gain_tags(tags) if t.lossy and cfg.replaygain == "off" else tags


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


def album_folders(items: Iterable[ExportItem]) -> dict[str, list[str]]:
    """``{destination: [absolute album folder]}`` of the tracks written: per album the common
    folder of its tracks (the album folder, discs included), or each folder when there is none."""
    per: dict[tuple[str, int | None], tuple[str, list[str]]] = {}
    for it in items:
        base = it.base_path
        if not base:
            continue
        per.setdefault((it.destination, it.album_id), (base, []))[1].append(posixpath.dirname(it.path))
    out: dict[str, list[str]] = {}
    for (dest, _aid), (base, dirs) in per.items():
        common = posixpath.commonpath(dirs) if dirs else ""
        for d in ([common] if common else sorted(set(dirs))):
            folder = posixpath.normpath(posixpath.join(base, d)) if d else base
            if folder not in out.setdefault(dest, []):
                out[dest].append(folder)
    return out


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
                if not is_temp_name(name):
                    continue
                p = cp / name
                if p.is_file() and not p.is_symlink() and p.resolve() not in keep:
                    try:
                        p.unlink()
                        n += 1
                    except OSError:
                        pass
    return n
