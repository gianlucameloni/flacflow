"""Workspace lifecycle: background loading job (scan + tag read), close, restart recovery."""

from __future__ import annotations

import contextlib
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from ..db.models import (
    Album,
    Change,
    Changeset,
    ExportItem,
    ExportRun,
    Picture,
    Track,
    Workspace,
    utcnow,
)
from ..settings import Settings
from . import general, overlay
from . import tags as T
from .events import EventBus
from .paths import resolve_inside, to_rel
from .scan import ScannedAlbum, natural_key, scan_tree


class WorkspaceError(Exception):
    pass


class WorkspaceBusy(WorkspaceError):
    pass


@dataclass
class Progress:
    stage: str = "idle"  # scanning | reading | saving | done
    done: int = 0
    total: int = 0
    message: str = ""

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


@dataclass
class WorkspaceManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    progress: Progress = field(default_factory=Progress)
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    # hooks (set by the app): after a successful load / before the workspace is wiped
    on_loaded: Callable[[], None] | None = None
    on_close: Callable[[], None] | None = None

    # -------------------------------------------------------------- queries

    def current(self, session: Session) -> Workspace | None:
        return session.exec(select(Workspace).order_by(Workspace.id)).first()  # type: ignore[arg-type]

    def is_loading(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -------------------------------------------------------------- startup recovery

    def recover(self) -> None:
        """A workspace left in 'loading' by a crash/restart cannot resume: flag it as errored."""
        with Session(self.engine) as s:
            ws = self.current(s)
            if ws is not None and ws.status == "loading":
                ws.status = "error"
                ws.error = "Caricamento interrotto: richiudi il workspace e riaprilo."
                s.add(ws)
                s.commit()

    # -------------------------------------------------------------- open

    def open(self, rel: str) -> Workspace:
        root = resolve_inside(self.settings.source, rel)
        if not root.is_dir():
            raise WorkspaceError("Cartella non trovata")
        with self._lock:
            with Session(self.engine) as s:
                if self.current(s) is not None:
                    raise WorkspaceBusy("Un workspace è già aperto: chiudilo prima.")
                rel_norm = to_rel(self.settings.source, root)
                ws = Workspace(root_rel=rel_norm, name=root.name or "source", status="loading")
                s.add(ws)
                s.commit()
                s.refresh(ws)
                ws_id = ws.id
            # every load owns its cancel token and progress object: a stuck old loader can never
            # observe (or write into) a newer workspace
            cancel = threading.Event()
            progress = Progress(stage="scanning", message="Scansione cartelle")
            self._cancel = cancel
            self.progress = progress
            self._thread = threading.Thread(
                target=self._run_load,
                args=(ws_id, root, cancel, progress),
                name="workspace-load",
                daemon=True,
            )
            self._thread.start()
        self.bus.publish("workspace.changed", {"status": "loading"})
        with Session(self.engine) as s:
            return s.get(Workspace, ws_id)  # type: ignore[return-value]

    # -------------------------------------------------------------- close

    def close(self) -> None:
        self._cancel.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=30)
        if self.on_close is not None:
            self.on_close()  # stops background jobs that read the tracks about to be deleted
        with overlay.MUTATION_LOCK, self._lock, Session(self.engine) as s:
            for model in (ExportItem, ExportRun, Change, Changeset, Track, Album, Picture, Workspace):
                for row in s.exec(select(model)).all():
                    s.delete(row)
                s.flush()
            s.commit()
        self._clear_blobs()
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
        self, ws_id: int, root: Path, cancel: threading.Event, progress: Progress
    ) -> None:
        try:
            self._load(ws_id, root, cancel, progress)
        except _Cancelled:
            return
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            if cancel.is_set():
                return
            with self._lock, Session(self.engine) as s:
                ws = s.get(Workspace, ws_id)
                if ws is not None and not cancel.is_set():
                    ws.status = "error"
                    ws.error = f"{type(exc).__name__}: {exc}"
                    s.add(ws)
                    s.commit()
                    self.progress = Progress(stage="error", message=str(exc))
                    self.bus.publish("workspace.changed", {"status": "error"})

    def _load(
        self, ws_id: int, root: Path, cancel: threading.Event, p: Progress
    ) -> None:
        settings = self.settings
        settings.ensure_dirs()

        def check() -> bool:
            return cancel.is_set()

        def on_found(n: int) -> None:
            p.done = n
            self._emit_progress(p)

        with Session(self.engine) as s:
            disc_regex = general.get_disc_regex(s, settings)
            cover_names = general.get_cover_names(s)
        scanned = scan_tree(
            root, disc_regex, on_progress=on_found, cancelled=check, cover_names=cover_names
        )
        if check():
            raise _Cancelled
        jobs: list[tuple[tuple[int, int], Path]] = [
            ((ai, ti), t.path) for ai, a in enumerate(scanned) for ti, t in enumerate(a.tracks)
        ]
        p.stage, p.done, p.total, p.message = "reading", 0, len(jobs), "Lettura tag"
        self._emit_progress(p, force=True)

        warnings: list[str] = []
        results: dict[tuple[int, int], LoadedTrack] = {}

        def read_one(item: tuple[tuple[int, int], Path]) -> tuple[tuple[int, int], Any]:
            idx, path = item
            if check():
                return idx, None
            try:
                st = path.stat()
                info = T.read_flac(path)
                for pic in info.pictures:
                    T.store_picture(settings.pictures_dir, pic)
                return idx, LoadedTrack(idx, info, st.st_size, st.st_mtime_ns)
            except Exception as exc:  # noqa: BLE001
                return idx, f"{path.name}: {exc}"

        with ThreadPoolExecutor(max_workers=4) as pool:
            for idx, res in pool.map(read_one, jobs):
                if isinstance(res, LoadedTrack):
                    results[idx] = res
                elif isinstance(res, str):
                    warnings.append(res)
                p.done += 1
                self._emit_progress(p)
        if check():
            raise _Cancelled

        p.stage, p.message = "saving", "Salvataggio"
        self._emit_progress(p, force=True)
        self._persist(ws_id, root, scanned, results, warnings, cancel)
        p.stage, p.message = "done", ""
        if not cancel.is_set():
            self.bus.publish("workspace.changed", {"status": "loaded"})
            if self.on_loaded is not None:
                with contextlib.suppress(Exception):  # a background check never fails the load
                    self.on_loaded()

    def _persist(
        self,
        ws_id: int,
        root: Path,
        scanned: list[ScannedAlbum],
        results: dict[tuple[int, int], LoadedTrack],
        warnings: list[str],
        cancel: threading.Event,
    ) -> None:
        src = self.settings.source
        n_albums = n_tracks = 0
        # the token is checked inside the same lock that ``close`` takes to delete: a cancelled
        # (stale) loader can never persist anything, and the ws id is never reused (AUTOINCREMENT)
        with self._lock, Session(self.engine) as s:
            ws = s.get(Workspace, ws_id)
            if ws is None or cancel.is_set() or ws.status != "loading":
                raise _Cancelled
            known_pics = {pic.hash for pic in s.exec(select(Picture)).all()}
            for ai, sa in enumerate(scanned):
                loaded = [
                    (ti, results[(ai, ti)]) for ti in range(len(sa.tracks)) if (ai, ti) in results
                ]
                if not loaded:
                    continue
                album = Album(
                    workspace_id=ws_id,
                    folder_rel=to_rel(src, sa.folder),
                    position=n_albums,
                    cover_file=to_rel(src, sa.cover_file) if sa.cover_file else None,
                )
                s.add(album)
                s.flush()
                n_albums += 1
                rows: list[Track] = []
                for ti, lt in loaded:
                    st = sa.tracks[ti]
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
                            rel_path=to_rel(src, st.path),
                            size=lt.size,
                            mtime_ns=lt.mtime_ns,
                            disc_folder=st.disc_folder,
                            suggested_disc=st.suggested_disc,
                            sample_rate=lt.info.sample_rate,
                            bit_depth=lt.info.bit_depth,
                            channels=lt.info.channels,
                            duration=lt.info.duration,
                            original_tags=lt.info.tags,
                            current_tags=_clone(lt.info.tags),
                            original_pictures=refs,
                            current_pictures=_clone(refs),
                        )
                    )
                rows.sort(key=_track_sort_key)
                for pos, row in enumerate(rows):
                    row.position = pos
                    s.add(row)
                n_tracks += len(rows)
            ws.status = "loaded"
            ws.loaded_at = utcnow()
            ws.track_count = n_tracks
            ws.album_count = n_albums
            ws.warnings = warnings
            s.add(ws)
            s.commit()


def _clone(obj: Any) -> Any:
    import copy

    return copy.deepcopy(obj)


def _track_sort_key(t: Track) -> tuple[Any, ...]:
    disc = T.leading_int(T.get_first(t.original_tags, "DISCNUMBER")) or t.suggested_disc or 1
    num = T.leading_int(T.get_first(t.original_tags, "TRACKNUMBER"))
    return (disc, num if num is not None else 10**9, natural_key(t.rel_path))


class _Cancelled(Exception):
    pass
