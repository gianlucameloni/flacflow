"""Destination check at load (DESIGN 14.3): what is already out there where the export would write.

A background job, started when a workspace is loaded and started again when the selected export
profile (template, base folders, destinations) changes. It reuses the export planner for the target
paths and then looks, per album and active destination, at two things:

* **Già presente**: the album folder the template computes already contains files;
* **Probabile doppione** (FLAC destination only): FLAC files with the same STREAMINFO audio MD5 as
  a track of the album, searched under the first level folder of the template (usually the artist).
  Only the FLAC header is read. The search is bounded to ``MAX_FLAC_SCAN`` files per search folder
  (a partial search says so).

The result is a warning, never blocking, shown on the album and again in the export preview. It
lives in memory: it is not saved and it goes away with the workspace (closing it, or the cleanup
after an export). Nothing is ever written.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import posixpath
import threading
import time
from collections.abc import Set
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from ..db.models import ExportProfile, Track, Workspace
from ..i18n import Msg, error_msg
from ..settings import Settings
from . import history, sources
from .events import EventBus
from .export import planner
from .export import profiles as prof
from .export.profiles import DESTINATIONS, dest_label, load_configs
from .paths import UnsafePathError

MAX_FLAC_SCAN = 2000  # FLAC headers read per search folder (per album search)
MAX_LISTED = 12  # files / paths listed per badge (the totals say how many there are)
MAX_WALK = 5000  # entries looked at in an album folder


def _shown(entry: dict[str, Any]) -> bool:
    """An album entry is reported when it has something to say (the MD5 note included)."""
    return bool(entry["present"] or entry["duplicates"] or entry.get("md5_missing"))


@dataclass
class _State:
    token: int = 0
    signature: str = ""
    profile_id: int | None = None
    destinations: list[str] = field(default_factory=list)
    workspace_id: int | None = None
    running: bool = False
    done: int = 0
    total: int = 0
    error: Any = None
    finished_at: float | None = None
    albums: dict[int, dict[str, Any]] = field(default_factory=dict)


def signature_for(session: Session, profile: ExportProfile, destinations: list[str], ws_id: int) -> str:
    cfg = prof.sanitize_config(session)
    blob = json.dumps(
        [ws_id, profile.id, profile.flac, profile.mp3, profile.opus,
         sorted(destinations), cfg.replacements],
        sort_keys=True, default=str,
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def album_files(folder: Path, cancel: threading.Event | None = None) -> tuple[list[str], int]:
    """``(first relative paths, total)`` of the files under ``folder`` (dot files ignored)."""
    out: list[str] = []
    total = 0
    seen = 0
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            seen += 1
            if name.startswith("."):
                continue
            total += 1
            if len(out) < MAX_LISTED:
                out.append((Path(dirpath) / name).relative_to(folder).as_posix())
        if seen >= MAX_WALK or (cancel is not None and cancel.is_set()):
            break
    return out, total


def index_flacs(
    folder: Path, cancel: threading.Event | None = None, limit: int | None = None
) -> tuple[dict[str, list[str]], bool]:
    """``({md5: [paths]}, truncated)`` of the FLAC files under ``folder``; reads only STREAMINFO."""
    limit = MAX_FLAC_SCAN if limit is None else limit
    out: dict[str, list[str]] = {}
    n = 0
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or not name.lower().endswith(".flac"):
                continue
            if n >= limit or (cancel is not None and cancel.is_set()):
                return out, n >= limit
            n += 1
            p = os.path.join(dirpath, name)
            md5 = history.streaminfo_md5(Path(p))
            if md5:
                out.setdefault(md5, []).append(p)
    return out, False


class DestinationCheckManager:
    def __init__(self, settings: Settings, engine: Engine, bus: EventBus) -> None:
        self.settings, self.engine, self.bus = settings, engine, bus
        self._restart_lock = threading.Lock()
        self._lock = threading.RLock()
        self._state = _State()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_emit = 0.0

    # -------------------------------------------------------------- control

    def is_running(self) -> bool:
        return self._state.running

    def reset(self) -> None:
        """Forget everything (workspace closed or cleaned up)."""
        with self._restart_lock:
            self.cancel(wait=True)
            with self._lock:
                self._state = _State(token=self._state.token + 1)
        self.bus.publish("destcheck.changed", {})

    def cancel(self, wait: bool = False) -> None:
        self._cancel.set()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=30)

    shutdown = cancel

    def start_default(self, force: bool = False) -> bool:
        """After a workspace load: first profile, its enabled destinations (``force``: check again
        even if it already ran for this configuration, e.g. after files were written)."""
        with Session(self.engine) as s:
            profile = s.exec(
                select(ExportProfile).order_by(ExportProfile.position, ExportProfile.id)  # type: ignore[arg-type]
            ).first()
            if profile is None:
                return False
            cfgs = load_configs(profile)
            dests = [d for d in DESTINATIONS if cfgs[d].enabled]
        return self.ensure(profile.id, dests, force) if dests else False  # type: ignore[arg-type]

    def ensure(self, profile_id: int, destinations: list[str], force: bool = False) -> bool:
        """Run the check for this profile/destinations unless it already ran (or is running) for
        exactly this configuration. Returns True when a job was started."""
        destinations = [d for d in DESTINATIONS if d in destinations]
        with Session(self.engine) as s:
            ws = s.exec(select(Workspace)).first()
            profile = s.get(ExportProfile, profile_id)
            if ws is None or ws.status != "loaded" or profile is None or not destinations:
                return False
            sig = signature_for(s, profile, destinations, ws.id)  # type: ignore[arg-type]
            ws_id = ws.id
        with self._restart_lock:
            with self._lock:
                st = self._state
                if not force and st.signature == sig and st.workspace_id == ws_id and st.error is None:
                    return False
            # The worker needs the state lock to finish. Serialize restarts without holding it
            # while waiting for the old worker.
            self.cancel(wait=True)
            with self._lock:
                self._cancel = threading.Event()
                self._state = _State(
                    token=st.token + 1, signature=sig, profile_id=profile_id, destinations=destinations,
                    workspace_id=ws_id, running=True,
                )
                st = self._state
                self._thread = threading.Thread(
                    target=self._run, args=(st, self._cancel), name="destination-check", daemon=True
                )
                self._thread.start()
        self._emit(force=True)
        return True

    # -------------------------------------------------------------- queries

    def view(self) -> dict[str, Any]:
        with self._lock:
            st = self._state
            return {
                "running": st.running,
                "done": st.done,
                "total": st.total,
                "error": st.error,
                "profile_id": st.profile_id,
                "destinations": st.destinations,
                "signature": st.signature,
                "finished_at": st.finished_at,
                "albums": {str(k): v for k, v in st.albums.items() if _shown(v)},
                "max_flac_scan": MAX_FLAC_SCAN,
            }

    def album(self, album_id: int) -> dict[str, Any] | None:
        """What the check found for an album; None when there is nothing to warn about."""
        with self._lock:
            e = self._state.albums.get(album_id)
            # (an MD5-only entry is for the export preview note, not for the album list)
            return e if e and (e["present"] or e["duplicates"]) else None

    def for_plan(
        self, signature: str, album_ids: list[int], *, renamed_albums: Set[int] = frozenset()
    ) -> dict[str, Any]:
        """The check result for an export preview: ``stale`` when it belongs to another profile."""
        with self._lock:
            st = self._state
            if st.signature != signature:
                return {"state": "stale", "albums": {}, "warnings": [], "notes": []}
            # Cached folder contents refer to profile paths. Audio duplicate and MD5 notes still apply.
            albums = {
                str(a): {**st.albums[a], "present": []} if a in renamed_albums else st.albums[a]
                for a in album_ids
                if a in st.albums and _shown(st.albums[a])
            }
            state = "running" if st.running else "done"
        warnings: list[str] = []
        notes: list[Any] = []
        for entry in albums.values():
            for p in entry.get("present", []):
                warnings.append(Msg("destcheck.already_present", name=entry["name"], label=p["label"], total=p["total"], folder=p["folder"]))
            for d in entry.get("duplicates", []):
                where = ", ".join(d["paths"][:2])
                warnings.append(Msg("destcheck.duplicate", name=entry["name"], tracks=d["tracks"], where=where))
            if entry.get("md5_missing"):  # informational: the search could not cover these tracks
                notes.append(
                    Msg("destcheck.md5_none", name=entry["name"]) if entry["md5_missing"] >= entry["md5_total"]
                    else Msg("destcheck.md5_some", name=entry["name"], n=entry["md5_missing"])
                )
        return {"state": state, "albums": albums, "warnings": warnings, "notes": notes}

    # -------------------------------------------------------------- the job

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.2:
            self._last_emit = now
            v = self.view()
            v.pop("albums", None)
            self.bus.publish("destcheck.progress", v)

    def _alive(self, st: _State, cancel: threading.Event) -> bool:
        return not cancel.is_set() and self._state is st

    def _run(self, st: _State, cancel: threading.Event) -> None:
        error: Any = None
        try:
            self._check(st, cancel)
        except planner.PlanError as exc:
            error = error_msg(exc)
        except Exception as exc:  # noqa: BLE001 - a background check never breaks anything
            error = Msg("error.exception", type=type(exc).__name__, error=str(exc))
        with self._lock:
            if self._state is st:
                st.running = False
                st.error = error if not cancel.is_set() else st.error
                st.finished_at = time.time()
        self._emit(force=True)
        self.bus.publish("destcheck.finished", {"error": error})

    def _check(self, st: _State, cancel: threading.Event) -> None:
        with Session(self.engine) as s:
            ws = s.get(Workspace, st.workspace_id)
            profile = s.get(ExportProfile, st.profile_id)
            if ws is None or profile is None:
                return
            plan = planner.make_plan(s, ws, self.settings, profile, list(st.destinations))
            cfgs = load_configs(profile)
            tracks: dict[int, list[Track]] = {}
            for t in s.exec(select(Track).where(Track.workspace_id == ws.id)).all():
                tracks.setdefault(t.album_id, []).append(t)
            md5s, missing = self._source_md5s(s, tracks)
        pairs: dict[tuple[int, str], list[str]] = {}
        for it in plan.items:
            if it.path and it.destination in plan.bases:
                pairs.setdefault((it.album_id, it.destination), []).append(it.path)
        with self._lock:
            st.total = len(pairs)
        index_cache: dict[str, tuple[dict[str, list[str]], bool]] = {}
        for (aid, d), paths in pairs.items():
            if not self._alive(st, cancel):
                return
            base = plan.bases[d]
            label = dest_label(d, cfgs[d])
            entry = st.albums.setdefault(aid, {"name": plan.albums.get(aid, ""), "present": [], "duplicates": []})
            folders = sorted({posixpath.dirname(p) for p in paths})
            common = posixpath.commonpath(folders) if folders else ""
            targets = [common] if common else folders
            own = [str((base / f).resolve()) for f in targets if f]
            for f in targets:
                if not f:
                    continue
                folder = base / f
                if folder.is_dir():
                    files, total = album_files(folder, cancel)
                    if total:
                        entry["present"].append(
                            {"destination": d, "label": label, "folder": str(folder), "files": files, "total": total}
                        )
            if d == "flac":
                self._duplicates(
                    entry, plan.bases[d], paths[0], md5s.get(aid, {}), own, index_cache, cancel,
                    missing.get(aid, 0), len(tracks.get(aid, [])),
                )
            with self._lock:
                st.done += 1
            self._emit()

    def _duplicates(
        self,
        entry: dict[str, Any],
        base: Path,
        sample: str,
        md5s: dict[str, int],
        own: list[str],
        cache: dict[str, tuple[dict[str, list[str]], bool]],
        cancel: threading.Event,
        missing: int = 0,
        total: int = 0,
    ) -> None:
        if "/" not in sample:
            return  # nothing above the file name to search in
        first = sample.split("/", 1)[0]
        search = base / first
        if not search.is_dir():
            return
        if missing:  # sources without STREAMINFO MD5 cannot be searched: say so, never stay silent
            entry["md5_missing"], entry["md5_total"] = missing, total
        if not md5s:
            return
        key = str(search)
        if key not in cache:
            cache[key] = index_flacs(search, cancel)
        index, truncated = cache[key]
        found: dict[str, int] = {}
        for md5 in md5s:
            for path in index.get(md5, []):
                if any(path == o or path.startswith(o + os.sep) for o in own):
                    continue  # that is the album's own folder: already "già presente"
                folder = os.path.dirname(path)
                found[folder] = found.get(folder, 0) + 1
        if found:
            ranked = sorted(found, key=lambda f: (-found[f], f))
            entry["duplicates"].append({
                "destination": "flac",
                "label": "FLAC",
                "tracks": max(found.values()),
                "paths": ranked[:MAX_LISTED],
                "search": key,
                "truncated": truncated,
            })

    def _source_md5s(
        self, session: Session, tracks: dict[int, list[Track]]
    ) -> tuple[dict[int, dict[str, int]], dict[int, int]]:
        """``({album id: {md5: tracks}}, {album id: tracks without MD5})`` of the sources' audio MD5
        (read once if missing)."""
        out: dict[int, dict[str, int]] = {}
        missing: dict[int, int] = {}
        dirty = False
        for aid, rows in tracks.items():
            for t in rows:
                if t.lossy:
                    continue  # no STREAMINFO MD5 in a lossy file: its destination is judged by the folder alone (DESIGN 18.15)
                if t.audio_md5 is None:
                    try:
                        path = sources.resolve_source(self.settings, t.rel_path)
                    except (UnsafePathError, OSError):
                        continue
                    if not path.exists():
                        continue
                    t.audio_md5 = history.streaminfo_md5(path) or ""
                    session.add(t)
                    dirty = True
                if t.audio_md5:
                    out.setdefault(aid, {})[t.audio_md5] = out.get(aid, {}).get(t.audio_md5, 0) + 1
                elif t.audio_md5 == "":
                    missing[aid] = missing.get(aid, 0) + 1
        if dirty:
            with contextlib.suppress(Exception):
                session.commit()
        return out, missing
