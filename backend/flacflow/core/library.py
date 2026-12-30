"""Permanent, read-only index of selected export and reference folders."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mutagen
from sqlalchemy import Engine, delete, func, insert
from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack, LibraryTrackValue, utcnow
from ..i18n import LocalizedError, Msg, error_msg
from ..settings import Settings
from . import external_ids, publication_view
from . import tags as T
from .editions import family_key
from .events import EventBus
from .export import destinations as dst
from .export.extras import MANIFEST_FORMAT, MANIFEST_VERSION
from .export.profiles import MANIFEST_NAME
from .general import get_cover_names, get_disc_regex
from .library_formats import selected_ids
from .library_media import (
    AUDIO_MIME,
    HEADER_REVISION,
    file_signature,
    musicbrainz_id,
    read_track,
    same_content,
    same_version,
    tag_number,
)
from .library_metadata import browse_values
from .scan import COVER_EXTS, disc_number, find_cover_file, natural_key
from .versions import normalized

log = logging.getLogger(__name__)


class LibraryError(LocalizedError):
    def __init__(self, msg: Msg, status: int = 400) -> None:
        super().__init__(msg)
        self.status = status


def _dir_identity(info: os.stat_result) -> str:
    return f"{info.st_dev}:{info.st_ino}"


class Access:
    """Use current permissions for each read, including lookups of previously indexed files."""

    def __init__(self, settings: Settings, *, folder_ids: list[int] | None = None) -> None:
        self.folder_ids = frozenset(folder_ids) if folder_ids is not None else None
        self.exports = [r.resolve() for r in settings.allowed_roots]
        self.references = [r.resolve() for r in dst.effective_reference_roots(settings)]
        self.guard = dst.Guard(settings, with_reference=False)
        self._recognized: dict[int | None, bool] = {}

    def kind(self, path: Path) -> str:
        if self.guard.dir_problem(path) is None:
            if any(path.is_relative_to(root) for root in self.exports):
                return "export"
            if any(path.is_relative_to(root) for root in self.references):
                return "reference"
        raise LibraryError(Msg("library.outside_roots"))

    def select(self, raw: str) -> tuple[Path, str]:
        if not dst.is_absolute_path(raw) or ".." in Path(raw).parts:
            raise LibraryError(Msg("path.invalid"))
        try:
            path = Path(raw).resolve()
            kind = self.kind(path)
            if not path.is_dir() or not os.access(path, os.R_OK | os.X_OK):
                raise LibraryError(Msg("library.folder_unavailable"), 404)
            return path, kind
        except (OSError, RuntimeError) as exc:
            raise LibraryError(Msg("library.folder_unavailable"), 404) from exc

    def indexed_root(self, folder: LibraryFolder) -> Path | None:
        if self.folder_ids is not None and folder.id not in self.folder_ids:
            return None
        try:
            path, kind = self.select(folder.path)
            if str(path) == folder.path and kind == folder.kind:
                return path
        except (LibraryError, OSError):
            pass
        return None

    def recognized(self, session: Session, folder: LibraryFolder) -> bool:
        """Tell a restarted share from another mount at the same path. One indexed file is enough."""
        if folder.id not in self._recognized:
            self._recognized[folder.id] = self._recognize(session, folder)
        return self._recognized[folder.id]

    def _recognize(self, session: Session, folder: LibraryFolder) -> bool:
        root = self.indexed_root(folder)
        try:
            if root is None or folder.identity in (None, _dir_identity(root.stat())):
                return root is not None
        except OSError:
            return False
        rows = session.exec(select(LibraryTrack.path, LibraryTrack.signature).join(LibraryAlbum)
                            .where(LibraryAlbum.folder_id == folder.id))
        return folder.track_count == 0 or any(self.file(root, path, signature) for path, signature in rows)

    def directory(self, root: Path | None, path: Path) -> bool:
        if root is None or not path.is_relative_to(root):
            return False
        try:
            return path.resolve(strict=True) == path and path.is_dir() and self.guard.dir_problem(path) is None
        except (OSError, RuntimeError):
            return False

    def file(self, root: Path | None, raw: str, signature: str | None = None) -> Path | None:
        path = Path(raw)
        if not self.directory(root, path.parent):
            return None
        try:
            info = path.lstat()
            if (stat.S_ISREG(info.st_mode) and not dst.is_link_stat(info)
                    and (signature is None or same_version(signature, info)) and os.access(path, os.R_OK)):
                return path
        except OSError:
            pass
        return None


def folder_view(session: Session, folder: LibraryFolder, access: Access) -> dict[str, Any]:
    return {"id": folder.id, "path": folder.path, "kind": folder.kind,
            "available": access.recognized(session, folder), "scanned_at": folder.scanned_at,
            "albums": folder.album_count, "tracks": folder.track_count}


def artist_counts(session: Session) -> dict[str, Any]:
    """Count indexed main artists, including offline copies, independently of browse filters."""
    count = func.count(func.distinct(LibraryTrackValue.key))
    by_folder = session.exec(
        select(LibraryAlbum.folder_id, count).select_from(LibraryTrackValue)
        .join(LibraryTrack).join(LibraryAlbum)
        .where(LibraryTrackValue.field == "main_artist").group_by(LibraryAlbum.folder_id)
    ).all()
    total = session.exec(select(count).where(LibraryTrackValue.field == "main_artist")).one()
    return {"total": total, "folders": dict(by_folder)}


def album_view(album: LibraryAlbum, folder: LibraryFolder, available: bool) -> dict[str, Any]:
    return {"id": album.id, "folder_id": folder.id, "folder": album.folder, "kind": folder.kind,
            "artist": album.artist, "title": album.title, "edition": album.edition, "edition_tag": album.edition_tag, "provider": album.provider,
            "source": album.source, "track_count": album.track_count, "formats": album.formats,
            "cover": bool(album.cover_path or album.cover_audio), "available": available}


def track_view(track: LibraryTrack, available: bool) -> dict[str, Any]:
    return {"id": track.id, "path": track.path, "title": track.title, "artist": track.artist,
            "disc": track.disc, "track": track.track, "format": track.format, "duration": track.duration,
            "channels": track.channels, "sample_rate": track.sample_rate, "size": track.size, "available": available}



@dataclass
class Progress:
    status: str = "idle"
    folder_id: int | None = None
    path: str | None = None
    files: int = 0
    albums: int = 0
    skipped: int = 0
    error: Msg | None = None
    scan_id: str | None = None


def _alive(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise InterruptedError


def _raise(exc: OSError) -> None:
    raise exc


def _manifest(path: Path) -> dict[str, Any]:
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return {}
        with path.open("rb") as file:
            data = file.read(1024**2 + 1)
        if len(data) > 1024**2:
            return {}
        doc = json.loads(data)
        if isinstance(doc, dict) and doc.get("format") == MANIFEST_FORMAT and doc.get("version") == MANIFEST_VERSION:
            return doc
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _text(value: Any) -> str | None:
    return value.strip()[:500] or None if isinstance(value, str) else None


def common(values: list[str | None]) -> str | None:
    distinct = {normalized(v) for v in values}
    return values[0] if values and len(distinct) == 1 and "" not in distinct else None


def metadata_key(artist: str | None, title: str | None) -> str | None:
    a, t = normalized(artist), normalized(title)
    return json.dumps([a, t], ensure_ascii=False) if a and t else None


def _partition(rows: list[dict[str, Any]]) -> list[tuple[tuple[str, str | None, str], list[dict[str, Any]]]]:
    """Separate distinct album tags in flat layouts, without splitting compilations by track artist."""
    titles: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        titles[normalized(T.get_first(row["album_tags"], "ALBUM"))].append(row)
    result = []
    for title, tracks in titles.items():
        # Different release IDs in one folder may identify separate editions of the same album.
        ids = {musicbrainz_id(T.get_first(t["album_tags"], "MUSICBRAINZ_ALBUMID")) for t in tracks} - {None}
        artists = {normalized(T.get_first(t["album_tags"], "ALBUMARTIST")) for t in tracks} - {""}
        groups: dict[tuple[str | None, str], list[dict[str, Any]]] = defaultdict(list)
        for row in tracks:
            tags = row["album_tags"]
            release = musicbrainz_id(T.get_first(tags, "MUSICBRAINZ_ALBUMID")) if len(ids) > 1 else None
            artist = normalized(T.get_first(tags, "ALBUMARTIST")) if len(artists) > 1 else ""
            groups[release, artist].append(row)
        result.extend(((title, release, artist), group) for (release, artist), group in groups.items())
    return result


def _album(
    folder: Path, partition: tuple[str, str | None, str], tracks: list[dict[str, Any]], art: str | None, manifest: dict[str, Any],
) -> dict[str, Any]:
    tags = [t["album_tags"] for t in tracks]
    title_tag = common([T.get_first(t, "ALBUM") for t in tags])
    artist_tag = (common([T.get_first(t, "ALBUMARTIST") for t in tags])
                  or common([T.get_first(t, "ALBUMARTIST") or T.get_first(row.get("browse_tags") or {}, "ARTIST")
                             or row["artist"] for t, row in zip(tags, tracks, strict=True)]))
    title = title_tag or folder.name
    # Match purchases on the established primary key, but display every credited artist.
    credits = [(row.get("browse_tags") or {}).get("ALBUMARTIST") or t.get("ALBUMARTIST")
               or (row.get("browse_tags") or {}).get("ARTIST") or [row["artist"]]
               for t, row in zip(tags, tracks, strict=True)]
    artist = common([" · ".join(names) for names in credits]) or ""
    release = musicbrainz_id(common([T.get_first(t, "MUSICBRAINZ_ALBUMID") for t in tags]))
    release_group = musicbrainz_id(common([T.get_first(t, "MUSICBRAINZ_RELEASEGROUPID") for t in tags]))
    publication = publication_view.summary(tags)
    edition_tag = publication.get("EDITION", {}).get("value")
    searchable = " ".join(field["value"] for field in publication.values() if field["value"])
    edition = " · ".join(dict.fromkeys(
        v for key in ("DATE", "LABEL", "CATALOGNUMBER", "MEDIA", "RELEASECOUNTRY")
        if (v := publication.get(key, {}).get("value"))
    )) or None
    summary = manifest.get("album")
    if (isinstance(summary, dict) and summary.get("album") and title_tag
            and normalized(_text(summary["album"])) != normalized(title_tag)):
        manifest = {}
    provider = _text(manifest.get("provider")) or common([T.get_first(t, "PROVIDER") for t in tags])
    from_source = manifest.get("source")
    source = _text(from_source.get("path")) if isinstance(from_source, dict) else None
    source = source or common([T.get_first(t, "SOURCE") for t in tags])
    formats = sorted({t["format"] for t in tracks})
    key_material = [str(folder), partition]
    key = hashlib.sha256(json.dumps(key_material).encode()).hexdigest()
    return {"key": key, "folder": str(folder), "artist": artist, "title": title, "artist_key": normalized(artist),
            **publication_view.identifiers(tags), "family_key": family_key(artist_tag, title_tag), "edition_tag": edition_tag,
            "title_key": normalized(title), "metadata_key": metadata_key(artist_tag, title_tag),
            "release_id": release, "release_group_id": release_group, "edition": edition,
            "provider": provider, "source": source,
            "search_text": normalized(" ".join([artist, title, str(folder), searchable, edition or "", provider or "", source or ""])),
            "track_count": len(tracks), "formats": formats, "cover_path": art,
            "sample_path": tracks[0]["path"], "sample_signature": tracks[0]["signature"],
            "cover_audio": next((t["path"] for t in tracks if t["embedded_cover"]), None)}


def _content_digest(path: Path, signature: str, cancel: threading.Event) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        if file_signature(os.fstat(stream.fileno())) != signature:
            raise OSError("audio changed before hashing")
        while chunk := stream.read(1024 * 1024):
            _alive(cancel)
            digest.update(chunk)
        if file_signature(os.fstat(stream.fileno())) != signature:
            raise OSError("audio changed during hashing")
    return digest.hexdigest()


def _same_file(track: LibraryTrack, row: dict[str, Any]) -> bool:
    return (same_content(track.signature, row["signature"])
            or bool(track.content_sha256) and track.content_sha256 == row["content_sha256"])


def _summarize(album: LibraryAlbum, tracks: list[LibraryTrack]) -> None:
    album.track_count = len(tracks)
    album.formats = sorted({t.format for t in tracks})
    album.sample_path, album.sample_signature = tracks[0].path, tracks[0].signature
    album.cover_audio = next((t.path for t in tracks if t.embedded_cover), None)


def _scan(
    root: Path, access: Access, previous: dict[str, dict[str, Any]], exported: dict[str, tuple[int, int, str]],
    disc_regex: str, cover_names: list[str], cancel: threading.Event, progress: Callable[..., None],
) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    kind = access.kind(root)
    disc_re = re.compile(disc_regex, re.IGNORECASE)
    families: dict[Path, list[dict[str, Any]]] = {}
    covers: dict[Path, str] = {}
    files = skipped = 0
    for directory, dirs, names in os.walk(root, followlinks=False, onerror=_raise):
        _alive(cancel)
        folder = Path(directory)
        if folder.resolve(strict=True) != folder or access.guard.dir_problem(folder) is not None:
            dirs.clear()
            continue
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (folder / d).is_symlink())
        tracks = []
        images = []
        for name in sorted(names, key=natural_key):
            _alive(cancel)
            if name.startswith("."):
                continue
            path = folder / name
            ext = path.suffix.lower()
            if ext in COVER_EXTS:
                if not path.is_symlink():
                    images.append(path)
                continue
            if ext not in AUDIO_MIME:
                continue
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or dst.is_link_stat(info):
                    continue
                signature = file_signature(info)
                old = previous.get(str(path))
                unchanged = old is not None and same_content(old["signature"], signature)
                if old and unchanged and old["browse_tags"] is not None and old.get("header_revision") == HEADER_REVISION:
                    track = {**old, "disc": tag_number(T.get_first(old["album_tags"], "DISCNUMBER"))}
                else:
                    track = read_track(path, signature)
                known = exported.get(str(path))
                if old and unchanged and old.get("content_sha256"):
                    track["content_sha256"] = old["content_sha256"]
                elif (known and known[:2] == (info.st_size, info.st_mtime_ns)
                      and (old is None or unchanged)):
                    track["content_sha256"] = known[2]
                else:
                    # Reading whole files dominates a scan on hard disks. Keep this the last resort.
                    track["content_sha256"] = _content_digest(path, signature, cancel)
                if file_signature(path.lstat()) != signature:
                    raise OSError("audio changed during scan")
                track["size"] = info.st_size
                tracks.append(track)
            except InterruptedError:
                raise
            except OSError as exc:
                if str(path) in previous:
                    raise LibraryError(Msg("library.scan_io", path=str(path))) from exc
                skipped += 1
            except (ValueError, OverflowError, mutagen.MutagenError):
                skipped += 1
            files += 1
            if files % 32 == 0:
                progress(files=files, skipped=skipped)
        if tracks:
            families[folder] = tracks
        if cover := find_cover_file(folder, images, cover_names):
            covers[folder] = str(cover)

    # Disc subdirectories sharing a parent are one album folder, following the workspace rule.
    children: dict[Path, list[Path]] = defaultdict(list)
    for folder in families:
        if folder != root:
            children[folder.parent].append(folder)
    for parent, subfolders in sorted(children.items(), key=lambda row: -len(row[0].parts)):
        _alive(cancel)
        discs = [disc_number(folder.name, disc_re) for folder in subfolders]
        if all(d is not None for d in discs):
            combined = families.setdefault(parent, [])
            for folder, number in zip(subfolders, discs, strict=True):
                for track in families.pop(folder):
                    combined.append(track if track["disc"] is not None else {**track, "disc": number})
                if folder in covers:
                    covers.setdefault(parent, covers[folder])
    catalog = []
    for folder, tracks in families.items():
        _alive(cancel)
        manifest = _manifest(folder / MANIFEST_NAME)
        for partition, group in _partition(tracks):
            # Keep mixed-codec albums intact unless positions recur across formats.
            copies: dict[str, list[dict[str, Any]]] = {}
            positions: dict[tuple[int, int], str] = {}
            repeated = False
            for row in group:
                codec = row["format"].partition(" ")[0]
                copies.setdefault(codec, []).append(row)
                if row["track"]:
                    position = (row["disc"] or 1, row["track"])
                    repeated |= positions.setdefault(position, codec) != codec
            if repeated and kind == "export":
                for i, codec in enumerate(sorted(copies)):
                    copy = _album(folder, partition, copies[codec], covers.get(folder), manifest)
                    if i:
                        copy["key"] += "-" + codec
                    catalog.append((copy, copies[codec]))
            else:
                catalog.append((_album(folder, partition, group, covers.get(folder), manifest), group))
    progress(files=files, skipped=skipped, albums=len(catalog), force=True)
    return catalog


def confirmed_missing(access: Access, folder: LibraryFolder, raw: str) -> bool:
    """Only a missing component under a readable root proves absence. Callers check Access.recognized."""
    root = access.indexed_root(folder)
    path = Path(raw)
    if root is None or not folder.identity or not path.is_relative_to(root) or ".." in path.parts:
        return False
    parent = root
    for part in path.relative_to(root).parts:
        child = parent / part
        try:
            info = child.lstat()
        except FileNotFoundError:
            return access.directory(root, parent) and access.indexed_root(folder) == root
        except OSError:
            return False
        if dst.is_link_stat(info) or not stat.S_ISDIR(info.st_mode):
            return False
        parent = child
    return False


class LibraryIndex:
    def __init__(self, settings: Settings, engine: Engine, bus: EventBus) -> None:
        self.settings = settings
        self.engine = engine
        self.bus = bus
        self._lock = threading.RLock()
        self._state = Progress()
        self._cancel = threading.Event()
        self._pending_exports: set[int] = set()
        self._thread: threading.Thread | None = None
        self._last_emit = 0.0

    def state(self) -> dict[str, Any]:
        with self._lock:
            return vars(self._state).copy()

    def _emit(self, *, force: bool = False, **progress: Any) -> None:
        with self._lock:
            for k, v in progress.items():
                setattr(self._state, k, v)
            now = time.monotonic()
            if force or now - self._last_emit >= 0.25:
                self._last_emit = now
                self.bus.publish("library.progress", self.state())

    def start(self, path: str | None = None, *, folder_id: int | None = None) -> dict[str, Any]:
        with self._lock, Session(self.engine) as session:
            if self._state.status == "running":
                raise LibraryError(Msg("library.scan_busy"), 409)
            access = Access(self.settings)
            if folder_id is None:
                folder_path, kind = access.select(path or "")
                for other in session.exec(select(LibraryFolder.path)):
                    existing = Path(other)
                    if folder_path.is_relative_to(existing) or existing.is_relative_to(folder_path):
                        raise LibraryError(Msg("library.overlapping_folder", path=existing), 409)
                folder = LibraryFolder(path=str(folder_path), kind=kind)
                session.add(folder)
                session.commit()
            else:
                folder = session.get(LibraryFolder, folder_id)
                if folder is None:
                    raise LibraryError(Msg("library.not_found"), 404)
                folder_path, kind = access.select(folder.path)
                if str(folder_path) != folder.path:
                    raise LibraryError(Msg("library.folder_unavailable"), 404)
            assert folder.id is not None
            self._state = Progress("running", folder.id, str(folder_path), scan_id=uuid.uuid4().hex)
            self._cancel = threading.Event()
            self._last_emit = 0.0
            state = self.state()
            self._thread = threading.Thread(target=self._run, args=(folder.id, folder_path, kind),
                                            daemon=True, name="library-scan")
            self._emit(force=True)
            self._thread.start()
        return state

    def after_export(self, folders: dict[str, list[str]]) -> None:
        """Coalesce written album paths by indexed export root. Reuse unchanged track signatures."""
        paths = {Path(raw) for group in folders.values() for raw in group}
        if not paths:
            return
        with Session(self.engine) as session:
            roots = session.exec(select(LibraryFolder).where(LibraryFolder.kind == "export"))
            affected = {
                root.id for root in roots if root.id is not None
                and any(p.is_relative_to(root.path) or Path(root.path).is_relative_to(p) for p in paths)
            }
        with self._lock:
            self._pending_exports.update(affected)
            self._start_pending()

    def export_scan(self, folders: set[int], *, start: bool) -> dict[str, Any]:
        """Share the export refresh queue without exposing other folders or paths."""
        with self._lock:
            current = self._state.folder_id if self._state.status == "running" else None
            if start:
                self._pending_exports.update(fid for fid in folders if fid != current)
                self._start_pending()
            visible = self._state.folder_id in folders
            running = visible and self._state.status == "running"
            return {"scanning": running or bool(self._pending_exports & folders),
                    "count": self._state.files if visible else 0}

    def _start_pending(self) -> None:
        while self._pending_exports and self._state.status != "running":
            folder_id = self._pending_exports.pop()
            try:
                self.start(folder_id=folder_id)
            except LibraryError:
                # The folder may have gone offline or been removed while another scan ran.
                log.info("Could not refresh indexed export folder %s", folder_id)

    def missing(self, ids: list[int], albums: bool, token: str | None) -> dict[str, Any]:
        """Preview a specific selection and repeat the same checks before forgetting it."""
        with self._lock, Session(self.engine) as session:
            if self._state.status == "running":
                raise LibraryError(Msg("library.scan_busy"), 409)
            access = Access(self.settings)
            field = LibraryTrack.album_id if albums else LibraryTrack.id
            rows = session.exec(
                select(LibraryTrack, LibraryAlbum, LibraryFolder)
                .join(LibraryAlbum, LibraryTrack.album_id == LibraryAlbum.id)
                .join(LibraryFolder, LibraryAlbum.folder_id == LibraryFolder.id)
                .where(col(field).in_(selected_ids(ids))).order_by(col(LibraryTrack.id))
            ).all()
            missing = [(t, a, f) for t, a, f in rows
                       if access.recognized(session, f) and confirmed_missing(access, f, t.path)]
            snapshot = [(t.id, t.path, t.signature, a.id, f.id, f.identity) for t, a, f in missing]
            digest = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()
            if token is None:
                return {"token": digest, "paths": [t.path for t, _, _ in missing],
                        "albums": len({a.id for _, a, _ in missing}), "checked": len(rows)}
            if not missing or digest != token:
                raise LibraryError(Msg("library.missing_changed"), 409)
            affected = {}
            for track, album, folder in missing:
                session.delete(track)
                folder.track_count -= 1
                affected[album.id] = (album, folder)
            session.flush()
            refreshed = defaultdict(list)
            for album, folder in affected.values():
                kept = session.exec(select(LibraryTrack).where(LibraryTrack.album_id == album.id)
                                    .order_by(col(LibraryTrack.id))).all()
                if not kept:
                    session.delete(album)
                    folder.album_count -= 1
                    continue
                _summarize(album, list(kept))
                refreshed[folder.id].append((album.id, [{**t.album_tags, **(t.browse_tags or {})} for t in kept]))
            for fid, groups in refreshed.items():
                external_ids.update(session, fid, groups)
            session.commit()
        self.bus.publish("library.changed", {})
        return {"removed": len(missing)}

    def remove(self, folder_id: int) -> None:
        with self._lock, Session(self.engine) as session:
            if self._state.status == "running" and self._state.folder_id == folder_id:
                raise LibraryError(Msg("library.scan_busy"), 409)
            row = session.get(LibraryFolder, folder_id)
            if row is None:
                raise LibraryError(Msg("library.not_found"), 404)
            session.delete(row)
            session.commit()
        self.bus.publish("library.changed", {})

    def cancel(self, wait: bool = False) -> dict[str, Any]:
        with self._lock:
            self._pending_exports.clear()
            self._cancel.set()
            thread = self._thread
        if wait and thread is not None:
            thread.join(timeout=15)
        return self.state()

    def _run(self, folder_id: int, root: Path, kind: str) -> None:
        # Imported here because history loads the listening code, which imports this module.
        from .history import verified_digests

        cancel = self._cancel
        status = "done"
        error = None
        try:
            access = Access(self.settings)
            identity = _dir_identity(root.stat())
            if not access.directory(root, root) or access.kind(root) != kind:
                raise LibraryError(Msg("library.folder_unavailable"), 404)
            with Session(self.engine) as session:
                cover_names = get_cover_names(session)
                disc_regex = get_disc_regex(session, self.settings)
                folder = session.get(LibraryFolder, folder_id)
                assert folder is not None
                if folder.identity and folder.identity != identity:
                    log.warning("Library folder %s identity changed: indexed device:inode %s, current %s",
                                folder_id, folder.identity, identity)
                old = session.exec(select(LibraryTrack).join(LibraryAlbum).where(LibraryAlbum.folder_id == folder_id))
                previous = {t.path: t.model_dump(exclude={"id", "album_id"}) for t in old}
                exported = verified_digests(session, root)
            catalog = _scan(root, access, previous, exported, disc_regex, cover_names, cancel, self._emit)
            _alive(cancel)
            current_access = Access(self.settings)
            if (_dir_identity(root.stat()) != identity or not current_access.directory(root, root)
                    or current_access.kind(root) != kind):
                raise LibraryError(Msg("library.folder_unavailable"), 404)
            self._publish(folder_id, catalog, kind, identity, cancel)
        except InterruptedError:
            status = "cancelled"
        except LibraryError as exc:
            status, error = "error", error_msg(exc)
        except OSError as exc:
            status, error = "error", Msg("library.scan_io", path=exc.filename or str(root))
        except Exception as exc:  # noqa: BLE001 - a scan error must not leave the job marked as running
            log.exception("Library scan failed for %s", root)
            status, error = "error", Msg("library.scan_failed", type=type(exc).__name__)
        with self._lock:
            self._emit(force=True, status=status, error=error)
            self.bus.publish("library.changed", {})
            self._start_pending()

    def _publish(
        self, folder_id: int, catalog: list[tuple[dict[str, Any], list[dict[str, Any]]]],
        kind: str, identity: str, cancel: threading.Event,
    ) -> None:
        with Session(self.engine) as session:
            folder = session.get(LibraryFolder, folder_id)
            assert folder is not None
            albums = {a.key: a for a in session.exec(select(LibraryAlbum).where(LibraryAlbum.folder_id == folder_id))}
            tracks = {t.path: t for t in session.exec(
                select(LibraryTrack).join(LibraryAlbum).where(LibraryAlbum.folder_id == folder_id)
            )}
            track_data = {t["path"]: t for _, rows in catalog for t in rows}
            # A different mount must not silently replace the indexed collection. After a restart, one disk
            # of a share can also be absent, so keep missing tracks until someone reviews them.
            remounted = bool(folder.identity) and folder.identity != identity
            if remounted and tracks and not any(
                path in track_data and _same_file(track, track_data[path]) for path, track in tracks.items()
            ):
                raise LibraryError(Msg("library.mount_changed"), 409)
            absent: dict[int, list[LibraryTrack]] = defaultdict(list)
            for path, track in list(tracks.items()):
                _alive(cancel)
                if remounted and path not in track_data:
                    absent[track.album_id].append(track)
                elif path not in track_data or not _same_file(track, track_data[path]):
                    session.delete(track)
                    del tracks[path]
            kept = sum(map(len, absent.values()))
            session.flush()
            targets = []
            for data, rows in catalog:
                _alive(cancel)
                album = albums.pop(data["key"], None)
                changed = album is None or any(getattr(album, k) != v for k, v in data.items())
                if album is None:
                    album = LibraryAlbum(folder_id=folder_id, first_indexed_at=time.time_ns() // 1_000_000, **data)
                    session.add(album)
                elif changed:
                    album.sqlmodel_update(data)
                targets.append((album, rows, changed or folder.kind != kind))
            session.flush()
            facets = []
            replace_ids: list[int] = []

            def write_values() -> None:
                session.flush()
                if replace_ids:
                    session.execute(delete(LibraryTrackValue).where(col(LibraryTrackValue.track_id).in_(replace_ids)))
                    replace_ids.clear()
                batch = [{"track_id": track.id, **value} for track, values in facets for value in values]
                if batch:
                    session.execute(insert(LibraryTrackValue), batch)
                facets.clear()

            for album, rows, changed in targets:
                album_data = album.model_dump()
                for row in rows:
                    _alive(cancel)
                    track = tracks.get(row["path"])
                    # Reuse facets only when the scan reused this exact header and
                    # the album context is unchanged (including manifest and artwork).
                    if (track is not None and not changed and track.album_id == album.id
                            and "search_text" in row and all(getattr(track, k) == v for k, v in row.items())):
                        continue
                    text, values = browse_values(row, album_data, kind)
                    updates = {"album_id": album.id, "search_text": text}
                    if track is None:
                        track = LibraryTrack(**{**row, **updates})
                        session.add(track)
                    else:
                        assert track.id is not None
                        replace_ids.append(track.id)
                        track.sqlmodel_update(row, update=updates)
                    facets.append((track, values))
                    if len(facets) >= 256:
                        write_values()
            write_values()  # attach existing tracks to their new album before cascading old albums
            external_ids.update(session, folder_id, (
                (a.id, [] if absent.get(a.id) else [{**r["album_tags"], **(r.get("browse_tags") or {})} for r in rows])
                for a, rows, _ in targets
            ))
            for album, rows, _ in targets:
                album.track_count = len(rows) + len(absent.pop(album.id, []))
            for album in albums.values():
                if missing := absent.get(album.id):
                    _summarize(album, missing)
                else:
                    session.delete(album)
            folder.kind = kind
            if not kept:
                folder.identity = identity  # otherwise the next scan would drop the missing tracks
            folder.scanned_at = utcnow().isoformat()
            folder.album_count = len(catalog) + len(absent)
            folder.track_count = len(track_data) + kept
            from .library_editions import reconcile

            reconcile(session)
            with self._lock:
                _alive(cancel)
                session.commit()
