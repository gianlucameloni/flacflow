"""Workspace lifecycle: background loading job (scan + tag read), close, restart recovery."""

from __future__ import annotations

import contextlib
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import (
    Album,
    AlbumRelease,
    Change,
    Changeset,
    ExportItem,
    ExportRun,
    FindingDismissal,
    Picture,
    ReplayGainCache,
    Suspended,
    Track,
    Workspace,
    utcnow,
)
from ..i18n import LocalizedError, Msg, error_msg
from ..settings import Settings
from . import (
    convert,
    cueimport,
    general,
    intl_import,
    lossy,
    overlay,
    processed,
    sources,
    suspended,
    zipimport,
)
from . import tags as T
from .assisted_workspace import clear_assisted
from .events import EventBus
from .export.mp3_encoder import ProcessRegistry
from .paths import resolve_inside, to_rel
from .scan import ScannedAlbum, natural_key, scan_tree


class WorkspaceError(LocalizedError):
    pass


class WorkspaceBusy(WorkspaceError):
    pass


@dataclass
class Progress:
    stage: str = "idle"  # scanning | reading | saving | done
    done: int = 0
    total: int = 0
    message: Any = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "done": self.done,
            "total": self.total,
            "message": self.message,
        }


@dataclass
class LoadedTrack:
    scanned_index: tuple[int, int]
    info: T.FlacInfo
    size: int
    mtime_ns: int
    staged: Path | None = None  # the converted FLAC when the source is not a FLAC (DESIGN 17.2)
    probe: convert.Probe | None = None
    lprobe: lossy.LossyProbe | None = None  # a lossy source, loaded as it is (DESIGN 18.15)


@dataclass
class WorkspaceManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    progress: Progress = field(default_factory=Progress)
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    registry: ProcessRegistry = field(default_factory=ProcessRegistry)  # conversion processes
    # hooks (set by the app): after a successful load / before the workspace is wiped
    on_loaded: Callable[[], None] | None = None
    on_close: Callable[[], None] | None = None

    # -------------------------------------------------------------- queries

    def current(self, session: Session) -> Workspace | None:
        """The user's workspace. The internal workspace of an automatic job (DESIGN 14.11) is
        never returned here, so no route can see or change it."""
        return session.exec(
            select(Workspace).where(col(Workspace.automatic).is_(False)).order_by(Workspace.id)  # type: ignore[arg-type]
        ).first()

    def current_any(self, session: Session) -> Workspace | None:
        """Whichever workspace exists (there is only one at a time), automatic or not."""
        return session.exec(select(Workspace).order_by(Workspace.id)).first()  # type: ignore[arg-type]

    def automatic_active(self) -> bool:
        with Session(self.engine) as s:
            ws = self.current_any(s)
            return ws is not None and ws.automatic

    def finishing_load(self) -> bool:
        """A loaded workspace may still be assigning providers and starting its checks."""
        worker = self._thread
        if worker and worker.is_alive():
            worker.join(timeout=5)
        return self.is_loading()

    def is_loading(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -------------------------------------------------------------- startup recovery

    def recover(self) -> None:
        """Startup recovery. A workspace left in 'loading' by a crash/restart cannot resume: flag
        it as errored. A ZIP workspace whose staging directory vanished is flagged too (the ZIP
        must be reopened: no silent re-extraction of tens of GB). Staging directories that no
        workspace references are purged."""
        keep: str | None = None
        with Session(self.engine) as s:
            ws = self.current_any(s)
            leftover = ws is not None and ws.automatic
            if ws is not None and ws.automatic and ws.status == "loaded":
                interrupted = s.exec(select(ExportRun).where(
                    ExportRun.workspace_id == ws.id,
                    col(ExportRun.status).in_(("running", "cancelled", "interrupted")),
                )).first()
                if interrupted is not None:
                    # Keep staged audio and the recovery plan for manual review.
                    # ExportManager.recover marks unfinished rows after this step.
                    ws.automatic = False
                    s.add(ws)
                    s.commit()
                    leftover = False
        if leftover:  # never automatically resume a job after a restart
            self.close()
        with Session(self.engine) as s:
            ws = self.current_any(s)
            if ws is not None and ws.status == "loading":
                ws.status = "error"
                ws.error = Msg("workspace.load_interrupted")
                if ws.staging_dir:  # extracted ZIP or converted sources: never resumed
                    zipimport.remove_staging(ws.staging_dir)
                    ws.staging_dir = None
                s.add(ws)
                s.commit()
            elif ws is not None and ws.staging_dir and ws.status == "loaded":
                if Path(ws.staging_dir).is_dir():
                    if sources.has_staged_tree(ws):
                        sources.register(ws.root_rel, Path(ws.staging_dir))
                    self._register_converted(s, ws.id)  # type: ignore[arg-type]
                    keep = ws.staging_dir
                else:
                    ws.status = "error"
                    ws.error = Msg("workspace.staging_missing")
                    ws.staging_dir = None
                    s.add(ws)
                    s.commit()
        with contextlib.suppress(OSError):
            with Session(self.engine) as s:
                saved = {Path(i["staging"]).resolve() for i in s.exec(select(Suspended.info)) if i["staging"]}
                for info in s.exec(select(Suspended.info)):
                    saved.update(Path(m["stage"]).resolve() for m in info.get("mounts", {}).values() if m.get("stage"))
                active = self.current_any(s)
                if active and active.status == "loaded":
                    for rel, item in active.mounts.items():
                        if item.get("stage"):
                            stage = Path(item["stage"])
                            sources.attach(rel, stage)
                            saved.add(stage.resolve())
            zipimport.purge_orphans(self.settings, keep, saved)

    def _register_converted(self, s: Session, ws_id: int) -> None:
        rows = s.exec(
            select(Track.rel_path, Track.staged_path).where(
                Track.workspace_id == ws_id, col(Track.staged_path).is_not(None)
            )
        ).all()
        sources.register_converted({rel: Path(sp) for rel, sp in rows if sp})

    # -------------------------------------------------------------- open

    def open(
        self,
        rel: str = "",
        automatic: bool = False,
        *,
        paths: Sequence[str] | None = None,
    ) -> Workspace:
        multi_roots: list[Path] | None = None
        pruned_rels: list[str] | None = None
        if paths is not None:
            if not paths:
                raise WorkspaceError(Msg("workspace.no_selection"))
            if len(paths) == 1:
                rel = paths[0]
            else:
                resolved_list: list[Path] = []
                for p in paths:
                    rp = resolve_inside(self.settings.source, p)
                    if rp.is_file() and rp.suffix.lower() in (".zip", ".cue"):
                        raise WorkspaceError(Msg("workspace.multi_folders_only"))
                    if not rp.is_dir():
                        raise WorkspaceError(Msg("workspace.folder_not_found"))
                    resolved_list.append(rp)
                pruned_rels = _prune_folder_rels(
                    [to_rel(self.settings.source, rp) for rp in resolved_list]
                )
                if len(pruned_rels) == 1:
                    rel = pruned_rels[0]
                    pruned_rels = None
                else:
                    multi_roots = [resolve_inside(self.settings.source, r) for r in pruned_rels]

        zip_plan: zipimport.ZipPlan | None = None
        cue_sheet: cueimport.CueSheet | None = None
        if multi_roots is not None and pruned_rels is not None:
            common_rel = _common_ancestor(pruned_rels)
            root = resolve_inside(self.settings.source, common_rel)
            rel_norm = common_rel
            ws_name = _multi_name(pruned_rels)
            source_roots = pruned_rels
        else:
            root = resolve_inside(self.settings.source, rel)
            if root.is_file() and root.suffix.lower() == ".zip":
                if self.is_busy():
                    raise WorkspaceBusy(self._busy_message())
                # raises ZipImportError (shown to the user) before anything is created
                zipimport.check_staging_location(self.settings)
                zip_plan = zipimport.inspect_zip(root, self.settings)
                zipimport.check_free_space(self.settings, zip_plan)
            elif root.is_file() and root.suffix.lower() == ".cue" and not automatic:
                if self.is_busy():
                    raise WorkspaceBusy(self._busy_message())
                zipimport.check_staging_location(self.settings)
                cue_sheet = cueimport.inspect_sheet(root)
            elif not root.is_dir():
                raise WorkspaceError(Msg("workspace.folder_not_found"))
            rel_norm = to_rel(self.settings.source, root)
            ws_name = root.name or "source"
            source_roots = [rel_norm]
        with self._lock:
            with Session(self.engine) as s:
                if self.current_any(s) is not None:
                    raise WorkspaceBusy(self._busy_message())
                if any(suspended.reserved(s, p) for p in source_roots):
                    raise WorkspaceBusy(Msg("workspace.reserved"))
                ws = Workspace(
                    root_rel=rel_norm,
                    source_roots=source_roots,
                    name=ws_name,
                    status="loading",
                    automatic=automatic,
                )
                if zip_plan is not None:
                    st = root.stat()
                    ws.source_kind = "zip"
                    ws.zip_size, ws.zip_mtime_ns = st.st_size, st.st_mtime_ns
                    ws.warnings = list(zip_plan.warnings)
                if cue_sheet is not None:
                    ws.source_kind = "cue"
                s.add(ws)
                s.commit()
                s.refresh(ws)
                ws_id = ws.id
                staging = root
                if sources.has_staged_tree(ws):
                    try:
                        staging = zipimport.new_staging_dir(self.settings, ws_id)  # type: ignore[arg-type]
                    except (OSError, zipimport.ZipImportError):
                        s.delete(ws)
                        s.commit()
                        raise
                    ws.staging_dir = str(staging)
                    s.add(ws)
                    s.commit()
                    sources.register(rel_norm, staging)
            # every load owns its cancel token and progress object: a stuck old loader can never
            # observe (or write into) a newer workspace
            cancel = threading.Event()
            progress = Progress(stage="scanning", message=Msg("progress.scanning"))
            if zip_plan is not None:
                progress = Progress(stage="extracting", message=Msg("progress.extracting"), total=zip_plan.total_bytes)
            if cue_sheet is not None:
                progress = Progress(stage="splitting", message=Msg("progress.splitting"), total=len(cue_sheet.tracks))
            self._cancel = cancel
            self.progress = progress
            self._thread = threading.Thread(
                target=self._run_load,
                args=(ws_id, staging, cancel, progress),
                kwargs={
                    "zip_job": (root, zip_plan) if zip_plan is not None else None,
                    "cue_sheet": cue_sheet,
                    "extra_roots": multi_roots,
                },
                name="workspace-load",
                daemon=True,
            )
            self._thread.start()
        self.bus.publish("workspace.changed", {"status": "loading"})
        with Session(self.engine) as s:
            return s.get(Workspace, ws_id)  # type: ignore[return-value]

    def append_source(self, session: Session, ws: Workspace, rel: str) -> None:
        path = resolve_inside(self.settings.source, rel)
        rel = to_rel(self.settings.source, path)
        roots = [Path(p.casefold()) for p in (ws.source_roots or [ws.root_rel])]
        selected = Path(rel.casefold())
        if suspended.reserved(session, rel) or any(
            selected.is_relative_to(r) or r.is_relative_to(selected) for r in roots
        ):
            raise WorkspaceError(Msg("workspace.add_overlap"))
        if ws.id is None:
            raise WorkspaceError(Msg("workspace.add_formats"))
        addition: dict[str, Any] = {"path": rel}
        sheet = None
        if ws.source_kind == "cue":
            addition["prior_cue"] = _cue_identity(self.settings, ws.root_rel)
        if ws.staging_dir and not sources.has_staged_tree(ws):
            addition["parent"] = ws.staging_dir
        job = None
        root = path
        if path.is_file() and path.suffix.lower() == ".zip":
            zipimport.check_staging_location(self.settings)
            plan = zipimport.inspect_zip(path, self.settings)
            zipimport.check_free_space(self.settings, plan)
            job = (path, plan)
            stat = path.stat()
            addition.update(size=stat.st_size, mtime=stat.st_mtime_ns)
            root = zipimport.new_staging_dir(self.settings, ws.id)
            sources.attach(rel, root)
        elif path.is_file() and path.suffix.lower() == ".cue":
            sheet = cueimport.inspect_sheet(path)
            addition["cue"] = _cue_identity(self.settings, rel)
            if any(m.get("image") == addition["cue"]["image"] for m in [*ws.mounts.values(), addition.get("prior_cue", {})]):
                raise WorkspaceError(Msg("workspace.add_overlap"))
            root = zipimport.new_staging_dir(self.settings, ws.id)
            sources.attach(rel, root)
        elif not path.is_dir():
            raise WorkspaceError(Msg("workspace.folder_not_found"))
        try:
            self._load(ws.id, root, threading.Event(), Progress(), job, sheet, addition=addition)
        except Exception:
            if addition.get("converted"):
                with Session(self.engine) as check:
                    current = self.current(check)
                    if current is None or not check.exec(select(Track.id).where(
                            col(Track.staged_path).in_(addition.get("outputs", [])))).first():
                        zipimport.remove_staging(addition["converted"])
            if job or sheet:
                with Session(self.engine) as check:
                    current = self.current(check)
                    if current is None or rel not in current.mounts:
                        sources.attach(rel, None)
                        zipimport.remove_staging(root)
            raise

    def is_busy(self) -> bool:
        with Session(self.engine) as s:
            return self.current_any(s) is not None

    def _busy_message(self) -> Msg:
        if self.automatic_active():
            return Msg("workspace.busy_automatic")
        return Msg("workspace.already_open")

    # -------------------------------------------------------------- close

    def close(self, *, completed: processed.Records | None = None) -> None:
        self._cancel.set()
        self.registry.kill_all()  # a conversion in progress stops now
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=30)
        if self.on_close is not None:
            self.on_close()  # stops background jobs that read the tracks about to be deleted
        with Session(self.engine) as s0:
            ws0 = self.current_any(s0)
            staging0 = ws0.staging_dir if ws0 is not None else None
            mounts = ws0.mounts if ws0 else {}
        with overlay.MUTATION_LOCK, self._lock, Session(self.engine) as s:
            # the workspace is a session (DESIGN 14.1): overlay, changesets, analysis and integrity
            # (columns of the tracks), the ReplayGain cache all go with it
            for model in (
                ExportItem, ExportRun, Change, Changeset, FindingDismissal, AlbumRelease, Track, Album, Picture, ReplayGainCache,
                Workspace,
            ):
                for row in s.exec(select(model)).all():
                    s.delete(row)
                s.flush()
            clear_assisted(s)
            if completed:
                processed.remember(s, self.settings, completed, "workspace")
            s.commit()
        self._clear_blobs()
        for item in mounts.values():
            zipimport.remove_staging(item.get("stage"))
        zipimport.remove_staging(staging0)  # the extracted copies never outlive the workspace
        sources.unregister()
        self.progress = Progress()
        self.bus.publish("workspace.changed", {"status": "empty"})

    def _clear_blobs(self) -> None:
        for d in (self.settings.pictures_dir, self.settings.thumbs_dir):
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
        self.settings.ensure_dirs()

    # -------------------------------------------------------------- background job

    def _emit_progress(self, p: Progress, force: bool = False) -> None:
        if p is not self.progress:  # superseded load: stay silent
            return
        now = time.monotonic()
        if force or now - getattr(self, "_last_emit", 0.0) > 0.1:
            self._last_emit = now
            self.bus.publish("workspace.progress", p.as_dict())

    def _run_load(
        self,
        ws_id: int,
        root: Path,
        cancel: threading.Event,
        progress: Progress,
        zip_job: tuple[Path, zipimport.ZipPlan] | None = None,
        cue_sheet: cueimport.CueSheet | None = None,
        extra_roots: list[Path] | None = None,
    ) -> None:
        try:
            self._load(ws_id, root, cancel, progress, zip_job, cue_sheet, extra_roots)
        except (_Cancelled, zipimport.ZipCancelled, convert.ConvertCancelled):
            self._drop_load_staging(ws_id, root, zip_job)  # partial extraction / conversion
            return
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            self._drop_load_staging(ws_id, root, zip_job)
            if cancel.is_set():
                return
            with self._lock, Session(self.engine) as s:
                ws = s.get(Workspace, ws_id)
                if ws is not None and not cancel.is_set():
                    ws.status = "error"
                    ws.error = (
                        error_msg(exc)
                        if isinstance(exc, zipimport.ZipImportError | convert.ConvertError | cueimport.CueError)
                        else Msg("workspace.exception", type=type(exc).__name__, error=str(exc))
                    )
                    ws.staging_dir = None
                    s.add(ws)
                    s.commit()
                    self.progress = Progress(stage="error", message=error_msg(exc))
                    self.bus.publish("workspace.changed", {"status": "error"})

    def _drop_load_staging(
        self, ws_id: int, root: Path, zip_job: tuple[Path, zipimport.ZipPlan] | None
    ) -> None:
        """A load that stops half way leaves no staging directory behind."""
        if zip_job is not None:
            zipimport.remove_staging(root)
        with Session(self.engine) as s:
            ws = s.get(Workspace, ws_id)
            staging = ws.staging_dir if ws is not None else None
        zipimport.remove_staging(staging)

    def _load(
        self,
        ws_id: int,
        root: Path,
        cancel: threading.Event,
        p: Progress,
        zip_job: tuple[Path, zipimport.ZipPlan] | None = None,
        cue_sheet: cueimport.CueSheet | None = None,
        extra_roots: list[Path] | None = None,
        addition: dict[str, Any] | None = None,
    ) -> None:
        settings = self.settings
        settings.ensure_dirs()
        zip_sha256 = None
        if zip_job is not None:
            from .history import file_sha256

            zip_file, zplan = zip_job
            zip_sha256 = file_sha256(zip_file)

            def on_bytes(done: int, total: int) -> None:
                p.done, p.total = done, total
                self._emit_progress(p)

            self._emit_progress(p, force=True)
            zipimport.extract(zip_file, zplan, root, cancel.is_set, on_bytes)
            if file_sha256(zip_file) != zip_sha256:
                raise zipimport.ZipImportError(Msg("zip.changed"))
            p.stage, p.done, p.total, p.message = "scanning", 0, 0, Msg("progress.scanning")
            self._emit_progress(p, force=True)
        if cue_sheet is not None:
            source = cueimport.read_image(cue_sheet)
            need = source.info.total_samples * source.info.channels * (source.info.bits_per_sample // 8)
            need += len(cue_sheet.tracks) * (sum(len(pic.data) for pic in source.pictures) + 2 * 1024**2)
            if shutil.disk_usage(root).free < need + settings.zip_free_margin:
                raise cueimport.CueError(Msg("cue.space"))

            def on_track(done: int) -> None:
                p.done = done
                self._emit_progress(p)

            self._emit_progress(p, force=True)
            cueimport.split(cue_sheet, source, root, self.registry, cancel, on_track)
            p.stage, p.done, p.total, p.message = "scanning", 0, 0, Msg("progress.scanning")
            self._emit_progress(p, force=True)

        def check() -> bool:
            return cancel.is_set()

        def on_found(n: int) -> None:
            p.done = n
            self._emit_progress(p)

        with Session(self.engine) as s:
            disc_regex = general.get_disc_regex(s, settings)
            cover_names = general.get_cover_names(s)
        if extra_roots:
            scanned: list[ScannedAlbum] = []
            seen_folders: set[Path] = set()
            base_found = 0
            src_resolved = settings.source.resolve()
            for sub_root in extra_roots:
                if check():
                    raise _Cancelled
                part = scan_tree(
                    sub_root,
                    disc_regex,
                    on_progress=lambda n, b=base_found: on_found(b + n),
                    cancelled=check,
                    cover_names=cover_names,
                )
                for album in part:
                    key = album.folder.resolve()
                    if key not in seen_folders:
                        seen_folders.add(key)
                        scanned.append(album)
                        base_found += len(album.tracks)
            scanned.sort(key=lambda a: natural_key(to_rel(src_resolved, a.folder)))
        else:
            scanned = scan_tree(
                root, disc_regex, on_progress=on_found, cancelled=check, cover_names=cover_names
            )
        if check():
            raise _Cancelled
        jobs: list[tuple[tuple[int, int], Path]] = [
            ((ai, ti), t.path) for ai, a in enumerate(scanned) for ti, t in enumerate(a.tracks)
        ]
        warnings: list[Any] = []
        if cue_sheet and cue_sheet.encoding_guess:
            warnings.append(Msg("cue.encoding_guess", encoding=cue_sheet.encoding_guess))
        # lossy files (MP3, AAC, Opus, Ogg) are read as they are: they never go through the conversion
        lossy_idx = {idx for idx, path in jobs if lossy.is_lossy_file(path)}
        converted = self._convert_sources(
            ws_id, [j for j in jobs if j[0] not in lossy_idx], cancel, p, warnings, zip_job is None, addition
        )
        jobs = [(idx, path) for idx, path in jobs if idx not in converted.failed]
        p.stage, p.done, p.total, p.message = "reading", 0, len(jobs), Msg("progress.reading")
        self._emit_progress(p, force=True)

        results: dict[tuple[int, int], LoadedTrack] = {}

        def read_one(item: tuple[tuple[int, int], Path]) -> tuple[tuple[int, int], Any]:
            idx, path = item
            if check():
                return idx, None
            try:
                staged = converted.staged.get(idx)
                st = (staged or path).stat()
                if idx in lossy_idx:
                    lp, ltags, lpics = lossy.read_lossy(path)
                    info = T.FlacInfo(ltags, lpics, lp.sample_rate, 0, lp.channels, lp.duration)
                else:
                    lp = None
                    info = T.read_flac(staged or path)
                for pic in info.pictures:
                    T.store_picture(settings.pictures_dir, pic)
                return idx, LoadedTrack(
                    idx, info, st.st_size, st.st_mtime_ns, staged, converted.probes.get(idx), lp
                )
            except Exception as exc:  # noqa: BLE001
                try:
                    name = sources.source_rel(settings, path)
                except (ValueError, OSError):
                    name = path.name
                return idx, Msg("workspace.read_failed", name=name, error=str(exc))

        with ThreadPoolExecutor(max_workers=4) as pool:
            for idx, res in pool.map(read_one, jobs):
                if isinstance(res, LoadedTrack):
                    results[idx] = res
                elif isinstance(res, dict):
                    warnings.append(res)
                p.done += 1
                self._emit_progress(p)
        if check():
            raise _Cancelled

        p.stage, p.message = "saving", Msg("progress.saving")
        self._emit_progress(p, force=True)
        if addition and (converted.failed or not results or len(results) != len(jobs)):
            raise WorkspaceError(Msg("workspace.add_incomplete"))
        self._persist(ws_id, root, scanned, results, warnings, cancel, zip_sha256, addition)
        p.stage, p.message = "done", ""
        if not cancel.is_set():
            self.bus.publish("workspace.changed", {"status": "loaded"})
            if self.on_loaded is not None:
                with contextlib.suppress(Exception):  # a background check never fails the load
                    self.on_loaded()

    def _convert_sources(
        self,
        ws_id: int,
        jobs: list[tuple[tuple[int, int], Path]],
        cancel: threading.Event,
        p: Progress,
        warnings: list[Any],
        allowed: bool,
        addition: dict[str, Any] | None = None,
    ) -> _Converted:
        """Convert every non-FLAC source into a FLAC in staging (DESIGN 17.2). Tracks that cannot
        be converted are reported as warnings and left out. Plain FLAC workspaces do nothing."""
        out = _Converted()
        todo = [(idx, path) for idx, path in jobs if path.suffix.lower() != ".flac"]
        if not todo or not allowed:
            return out
        settings = self.settings
        with Session(self.engine) as s:
            dsd_setting = general.get_dsd_rate(s)
        p.stage, p.done, p.total, p.message = "converting", 0, len(todo), Msg("progress.converting")
        self._emit_progress(p, force=True)
        probes: dict[tuple[int, int], convert.Probe] = {}
        for idx, path in todo:
            if cancel.is_set():
                raise _Cancelled
            try:
                probes[idx] = convert.probe(path, dsd_setting)
            except convert.ConvertError as exc:
                warnings.append(error_msg(exc))
                out.failed.add(idx)
        if not probes:
            return out
        need = sum(convert.estimate_bytes(x) for x in probes.values()) + settings.zip_free_margin
        zipimport.check_staging_location(settings)
        free = convert.free_space(settings.staging_dir)
        if free < need:
            raise convert.ConvertError(
                Msg("convert.no_space", need=convert.fmt_gb(need), free=convert.fmt_gb(free))
            )
        staging = zipimport.new_staging_dir(settings, ws_id)
        if addition is not None:
            addition["converted"] = str(staging)
            if parent := addition.get("parent"):
                nested = Path(parent) / staging.name
                staging.rename(nested)
                staging = nested
                addition["converted"] = str(staging)
        else:
            with self._lock, Session(self.engine) as s:
                ws = s.get(Workspace, ws_id)
                if ws is None or cancel.is_set():
                    zipimport.remove_staging(staging)
                    raise _Cancelled
                ws.staging_dir = str(staging)
                s.add(ws)
                s.commit()

        def one(item: tuple[tuple[int, int], convert.Probe]) -> tuple[tuple[int, int], Any]:
            idx, pr = item
            if cancel.is_set():
                return idx, None
            rel = sources.source_rel(settings, pr.path)
            dest = staging / convert.staged_name(rel)
            try:
                from .history import file_sha256

                pr.original_sha256 = file_sha256(pr.path)
                convert.convert_file(pr, dest, cancel.is_set, self.registry)
                if file_sha256(pr.path) != pr.original_sha256:
                    dest.unlink(missing_ok=True)
                    return idx, Msg("cleanup.modified")
                return idx, dest
            except convert.ConvertCancelled:
                return idx, None
            except convert.ConvertError as exc:
                return idx, error_msg(exc)

        with ThreadPoolExecutor(max_workers=max(1, settings.max_encoders)) as pool:
            for idx, res in pool.map(one, probes.items()):
                if isinstance(res, Path):
                    out.staged[idx] = res
                    out.probes[idx] = probes[idx]
                elif res is not None:
                    warnings.append(res)
                    out.failed.add(idx)
                p.done += 1
                self._emit_progress(p)
        if cancel.is_set():
            raise _Cancelled
        if addition is not None:
            addition["outputs"] = [str(path) for path in out.staged.values()]
        return out

    def _persist(
        self,
        ws_id: int,
        root: Path,
        scanned: list[ScannedAlbum],
        results: dict[tuple[int, int], LoadedTrack],
        warnings: list[str],
        cancel: threading.Event,
        zip_sha256: str | None = None,
        addition: dict[str, Any] | None = None,
    ) -> None:
        settings = self.settings

        def ident(path: Path) -> str:  # identity: plain path or ``zip!inner``
            return sources.source_rel(settings, path)

        n_albums = n_tracks = 0
        conv_map: dict[str, Path] = {}
        imported: list[Track] = []
        # the token is checked inside the same lock that ``close`` takes to delete: a cancelled
        # (stale) loader can never persist anything, and the ws id is never reused (AUTOINCREMENT)
        with Session(self.engine) as s, overlay.mutation(s), self._lock:
            ws = s.get(Workspace, ws_id)
            if ws is None or cancel.is_set() or ws.status != ("loaded" if addition else "loading"):
                raise _Cancelled
            if addition:
                existing = s.exec(select(Album).where(Album.workspace_id == ws.id)).all()
                n_albums = max((a.position for a in existing), default=-1) + 1
                n_tracks = ws.track_count
                mounts = dict(ws.mounts)
                if sources.is_zip(ws):
                    mounts[ws.root_rel] = dict(stage=ws.staging_dir, sha=ws.zip_sha256,
                                                size=ws.zip_size, mtime=ws.zip_mtime_ns)
                    ws.staging_dir = None
                if "prior_cue" in addition:
                    mounts[ws.root_rel] = dict(stage=ws.staging_dir, **addition["prior_cue"])
                    ws.staging_dir = None
                if "cue" in addition:
                    if _cue_identity(settings, addition["path"]) != addition["cue"]:
                        raise WorkspaceError(Msg("plan.source_changed"))
                    mounts[addition["path"]] = dict(stage=str(root), **addition["cue"])
                if addition.get("converted") and not ws.staging_dir:
                    ws.staging_dir = addition["converted"]
                if zip_sha256:
                    mounts[addition["path"]] = dict(stage=str(root), sha=zip_sha256,
                                                     size=addition["size"], mtime=addition["mtime"])
                ws.mounts = mounts
                ws.source_roots = [*(ws.source_roots or [ws.root_rel]), addition["path"]]
                ws.root_rel = _common_ancestor(ws.source_roots)
                ws.source_kind = "mixed" if mounts else "folder"
            import_mode = "keep" if addition else intl_import.get_mode(s)
            known_pics = {pic.hash for pic in s.exec(select(Picture)).all()}
            for ai, sa in enumerate(scanned):
                loaded = [
                    (ti, results[(ai, ti)]) for ti in range(len(sa.tracks)) if (ai, ti) in results
                ]
                if not loaded:
                    continue
                album = Album(
                    workspace_id=ws_id,
                    folder_rel=ident(sa.folder),
                    position=n_albums,
                    cover_file=ident(sa.cover_file) if sa.cover_file else None,
                )
                s.add(album)
                s.flush()
                n_albums += 1
                rows: list[Track] = []
                for ti, lt in loaded:
                    st = sa.tracks[ti]
                    if lt.staged:
                        conv_map[ident(st.path)] = lt.staged
                    refs = []
                    for pic in lt.info.pictures:
                        if pic.hash not in known_pics:
                            s.add(
                                Picture(
                                    hash=pic.hash,
                                    mime=pic.mime,
                                    ext=pic.ext,
                                    width=pic.width,
                                    height=pic.height,
                                    size=pic.size,
                                )
                            )
                            known_pics.add(pic.hash)
                        refs.append(
                            {"hash": pic.hash, "type": pic.pic_type, "description": pic.description}
                        )
                    rows.append(
                        Track(
                            workspace_id=ws_id,
                            album_id=album.id,  # type: ignore[arg-type]
                            rel_path=ident(st.path),  # the original file, converted or not
                            size=lt.size,
                            mtime_ns=lt.mtime_ns,
                            disc_folder=st.disc_folder,
                            suggested_disc=st.suggested_disc,
                            sample_rate=lt.info.sample_rate,
                            bit_depth=lt.info.bit_depth,
                            channels=lt.info.channels,
                            duration=lt.info.duration,
                            audio_md5=lt.info.audio_md5,
                            original_tags=lt.info.tags,
                            current_tags=_clone(lt.info.tags),
                            original_pictures=refs,
                            current_pictures=_clone(refs),
                            src_format=lt.probe.fmt if lt.probe else None,
                            staged_path=str(lt.staged) if lt.staged else None,
                            conversion=lt.probe.details() if lt.probe else None,
                            lossy=lt.lprobe is not None,
                            codec=lt.lprobe.codec if lt.lprobe else None,
                            bitrate=lt.lprobe.bitrate if lt.lprobe else None,
                            bitrate_mode=lt.lprobe.mode if lt.lprobe else None,
                            vbr_quality=lt.lprobe.vbr_quality if lt.lprobe else None,
                        )
                    )
                rows.sort(key=_track_sort_key)
                for pos, row in enumerate(rows):
                    row.position = pos
                    s.add(row)
                    if import_mode != "keep" and any(T.is_original_key(key) for key in row.original_tags):
                        imported.append(row)
                n_tracks += len(rows)
            ws.zip_sha256 = None if addition else zip_sha256
            ws.status = "loaded"
            ws.loaded_at = utcnow()
            ws.track_count = n_tracks
            ws.album_count = len(existing) + len(scanned) if addition else n_albums
            ws.warnings = [*ws.warnings, *warnings]  # keeps the ZIP's own (symlinks skipped...)
            s.add(ws)
            if conv_map and addition:
                s.flush()
                self._register_converted(s, ws_id)
            elif conv_map:
                sources.register_converted(conv_map)  # before the workspace turns "loaded"
            if imported and import_mode == "restore":
                s.flush()
                plan = intl_import.make_plan(imported, general.get_intl_format(s), cue=ws.source_kind == "cue")
                intl_import.apply(s, ws, plan, show_skipped=True)
            else:
                if imported:
                    ws.intl_import_status = "pending"
                s.commit()


def discard_session_cache(session: Session, keep_album_ids: set[int] | None = None) -> None:
    """Drop what only makes sense for the workspace being worked on (the ReplayGain cache, and the findings kept as is of the
    albums that are gone); used after a cleanup that follows an export (DESIGN 14.1). A partial cleanup keeps the workspace:
    the albums still in it (``keep_album_ids``) keep their "Keep as is" choices. The caller commits."""
    for row in session.exec(select(ReplayGainCache)).all():
        session.delete(row)
    keep = keep_album_ids or set()
    for model in (FindingDismissal, AlbumRelease):  # a dismissal or a picked release never outlives its album
        for row in session.exec(select(model)).all():
            if row.album_id not in keep:
                session.delete(row)


def _clone(obj: Any) -> Any:
    import copy

    return copy.deepcopy(obj)


def _track_sort_key(t: Track) -> tuple[Any, ...]:
    disc = T.leading_int(T.get_first(t.original_tags, "DISCNUMBER")) or t.suggested_disc or 1
    num = T.leading_int(T.get_first(t.original_tags, "TRACKNUMBER"))
    return (disc, num if num is not None else 10**9, natural_key(t.rel_path))


class _Cancelled(Exception):
    pass


def _prune_folder_rels(rels: Sequence[str]) -> list[str]:
    """Deduplicate folder paths and drop children covered by an already-selected ancestor."""
    unique = sorted(dict.fromkeys(rels), key=lambda r: (r.count("/") if r else -1, natural_key(r)))
    if "" in unique:
        return [""]
    kept: list[str] = []
    for rel in unique:
        if any(rel == parent or rel.startswith(parent + "/") for parent in kept):
            continue
        kept.append(rel)
    return sorted(kept, key=natural_key)


def _cue_identity(cfg: Settings, rel: str) -> dict[str, Any]:
    path = resolve_inside(cfg.source, rel)
    image = cueimport.inspect_sheet(path).image
    stat, audio = path.stat(), image.stat()
    return dict(cue=True, size=stat.st_size, mtime=stat.st_mtime_ns, image=to_rel(cfg.source, image),
                image_size=audio.st_size, image_mtime=audio.st_mtime_ns)


def _common_ancestor(rels: Sequence[str]) -> str:
    split = [r.split("/") if r else [] for r in rels]
    common: list[str] = []
    for parts in zip(*split, strict=False):
        if len(set(parts)) == 1:
            common.append(parts[0])
        else:
            break
    return "/".join(common)


def _multi_name(rels: Sequence[str]) -> str:
    names = [r.rsplit("/", 1)[-1] if r else "source" for r in rels]
    if len(names) <= 2:
        return ", ".join(names)
    return f"{names[0]}, {names[1]} (+{len(names) - 2})"


@dataclass
class _Converted:
    staged: dict[tuple[int, int], Path] = field(default_factory=dict)
    probes: dict[tuple[int, int], convert.Probe] = field(default_factory=dict)
    failed: set[tuple[int, int]] = field(default_factory=set)
