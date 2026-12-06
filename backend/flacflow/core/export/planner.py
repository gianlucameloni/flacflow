"""Export planner (DESIGN 6.2): output paths, blocking errors, existing files, plan token."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import posixpath
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ...db.models import Album, EncoderProfile, ExportProfile, Track, Workspace
from ...settings import Settings
from .. import duplicates as dup
from .. import history as hist
from .. import sources
from .. import tags as T
from .. import template as tpl
from ..integrity import effective_status
from ..overlay import OverlayError, validate_key
from ..paths import UnsafePathError, resolve_inside
from ..providers import load_book
from ..summary import album_summary
from . import destinations as dst
from . import extras as ex
from . import lossy_encoder as lossy
from .profiles import (
    DESTINATIONS,
    MANIFEST_NAME,
    PLAYLIST_EXT,
    FlacConfig,
    Mp3Config,
    OpusConfig,
    dest_label,
    load_configs,
    sanitize_config,
)

REQUIRED_VARS = {"title", "track"}  # an empty value for these is always an error


EXT = {"flac": "flac", "mp3": "mp3"}  # the Opus/AAC extension depends on the profile's codec


class PlanError(Exception):
    pass


@dataclass
class PlanItem:
    track_id: int
    album_id: int
    destination: str
    src_rel: str
    path: str  # relative to the destination base path ("" when it cannot be computed)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    exists: bool = False
    integrity: str = "ok"  # effective integrity status of the source track
    forced: bool = False  # corrupt source exported on explicit request

    def view(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "integrity": self.integrity,
            "forced": self.forced,
            "album_id": self.album_id,
            "destination": self.destination,
            "src_rel": self.src_rel,
            "path": self.path,
            "errors": self.errors,
            "warnings": self.warnings,
            "exists": self.exists,
        }


@dataclass
class CoverItem:
    album_id: int
    destination: str
    path: str
    errors: list[str] = field(default_factory=list)
    exists: bool = False
    # another destination writes this very cover.jpg (same folder): written once, by that one
    shared: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
            "shared": self.shared,
        }


@dataclass
class ExtraItem:
    """A file copied next to the album (DESIGN 13.7)."""

    album_id: int
    destination: str
    src_rel: str  # identity of the source file
    src: Path
    size: int
    mtime_ns: int
    path: str  # relative to the destination base path
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "src_rel": self.src_rel,
            "size": self.size,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
        }


@dataclass
class ManifestItem:
    """``flacflow.json`` of one album folder (DESIGN 13.8). ``folder`` is relative to the base."""

    album_id: int
    destination: str
    folder: str
    path: str
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
        }


@dataclass
class PlaylistItem:
    """``<album>.m3u8`` of one album folder of a destination (DESIGN 13.11). ``folder`` is relative
    to the base path; the playlist lists only the tracks written under that folder."""

    album_id: int
    destination: str
    folder: str
    path: str
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
        }


@dataclass
class AlbumSplit:
    """One album that would be written to more than one folder for a destination."""

    album_id: int
    album_name: str
    destination: str
    folders: list[dict[str, Any]]  # [{"folder", "count", "main"}]
    culprits: list[dict[str, Any]]  # tracks outside the main folder(s)
    fixable: bool  # a one-click ALBUMARTIST fix applies

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "album_name": self.album_name,
            "destination": self.destination,
            "folders": self.folders,
            "culprits": self.culprits,
            "fixable": self.fixable,
            "hint": "Imposta ALBUMARTIST sull'album per scrivere tutte le tracce nella stessa cartella.",
        }


@dataclass
class ExportPlan:
    profile_id: int
    profile_name: str
    destinations: list[str]
    album_ids: list[int]
    items: list[PlanItem]
    covers: list[CoverItem]
    errors: list[str]  # plan-level blocking errors
    warnings: list[str]
    token: str
    albums: dict[int, str] = field(default_factory=dict)
    splits: list[AlbumSplit] = field(default_factory=list)
    previous: list[hist.PreviousExport] = field(default_factory=list)
    bases: dict[str, Path] = field(default_factory=dict)  # destination -> effective base path
    extras: list[ExtraItem] = field(default_factory=list)
    manifests: list[ManifestItem] = field(default_factory=list)
    playlists: list[PlaylistItem] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)  # destination -> "FLAC" / "MP3" / "Opus" / "AAC"
    duplicates: list[dict[str, Any]] = field(default_factory=list)  # possible repeated purchases

    def target_paths(self) -> list[str]:
        """Absolute path of every file this plan writes or would write (all destinations, shared
        and already-existing ones included)."""
        out = [str(self.bases[i.destination] / i.path) for i in self.items if i.path and i.destination in self.bases]
        out += [str(self.bases[c.destination] / c.path) for c in self.covers if c.path and c.destination in self.bases]
        out += [str(self.bases[e.destination] / e.path) for e in (*self.extras, *self.manifests, *self.playlists)
                if e.path and e.destination in self.bases]
        return out

    @property
    def error_count(self) -> int:
        return (
            len(self.errors)
            + sum(1 for i in self.items if i.errors)
            + sum(1 for c in self.covers if c.errors)
            + sum(1 for e in (*self.extras, *self.manifests, *self.playlists) if e.errors)
        )

    @property
    def existing_count(self) -> int:
        return (
            sum(1 for i in self.items if i.exists)
            + sum(1 for c in self.covers if c.exists and not c.shared)
            + sum(1 for e in (*self.extras, *self.manifests, *self.playlists) if e.exists)
        )

    def view(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "profile_id": self.profile_id,
            "profile_name": self.profile_name,
            "destinations": self.destinations,
            "bases": {d: str(p) for d, p in self.bases.items()},
            "album_ids": self.album_ids,
            "albums": {str(k): v for k, v in self.albums.items()},
            "errors": self.errors,
            "warnings": self.warnings,
            "error_count": self.error_count,
            "existing_count": self.existing_count,
            "splits": [x.view() for x in self.splits],
            "previous_exports": {
                d: [p.view() for p in self.previous if p.destination == d] for d in self.destinations
            },
            "item_count": len(self.items),
            "items": [i.view() for i in self.items],
            "covers": [c.view() for c in self.covers],
            "extras": [e.view() for e in self.extras],
            "manifests": [m.view() for m in self.manifests],
            "playlists": [m.view() for m in self.playlists],
            "labels": self.labels,
            "duplicates": self.duplicates,
            "ok": self.error_count == 0,
        }


def _norm_key(path: str) -> str:
    """Collision key: SMB is case-insensitive (and macOS normalizes unicode)."""
    return unicodedata.normalize("NFC", path).casefold()


def base_problem(root: Path) -> str | None:
    """Why files cannot be written under ``root`` (None if they can).

    A missing root is fine when its nearest existing ancestor is writable (it gets created).
    """
    cur = root
    while not cur.exists():
        if cur.parent == cur:
            return "non esiste"
        cur = cur.parent
    if not cur.is_dir():
        return "non è una cartella"
    if not os.access(cur, os.W_OK | os.X_OK):
        return "non è scrivibile (controlla permessi, PUID/PGID e il montaggio del volume)"
    return None


class _DirCache:
    """Case-insensitive existence checks on a base path, one listdir per directory.

    The destinations may share a base path, so one cache serves both: every planned path is
    *reserved* (as a virtual entry) and later plans adopt its spelling instead of creating a
    case-variant twin on a case-sensitive filesystem. Virtual entries never count as existing.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self._dirs: dict[str, dict[str, tuple[str, bool]]] = {}  # norm -> (name, virtual)

    def _listing(self, rel_dir: str) -> dict[str, tuple[str, bool]]:
        if rel_dir not in self._dirs:
            p = self.root / rel_dir if rel_dir else self.root
            try:
                self._dirs[rel_dir] = {_norm_key(n): (n, False) for n in os.listdir(p)}
            except OSError:
                self._dirs[rel_dir] = {}
        return self._dirs[rel_dir]

    def canonical(self, rel: str) -> tuple[str, bool]:
        """``(real_rel, exists)`` for a planned path.

        Components that exist on disk (matched case-insensitively, like SMB would) are replaced by
        their actual spelling - so files are written into the existing directories instead of
        creating case-variant twins on a case-sensitive filesystem - and the remaining,
        not-yet-existing tail keeps the planned spelling. ``exists`` is True when the whole path
        exists on disk (as an entry of any kind).
        """
        parts = rel.split("/")
        cur = ""
        virt = False
        for i, part in enumerate(parts):
            hit = self._listing(cur).get(_norm_key(part))
            if hit is None:
                tail = "/".join(parts[i:])
                return (posixpath.join(cur, tail) if cur else tail), False
            actual, virtual = hit
            cur = posixpath.join(cur, actual) if cur else actual
            virt = virt or virtual
            if i < len(parts) - 1 and not virt and not (self.root / cur).is_dir():
                tail = "/".join(parts[i + 1 :])
                return posixpath.join(cur, tail), False
        return cur, not virt

    def reserve(self, rel: str) -> None:
        """Remember a planned path so that the next plan with the same name (any case) reuses it."""
        cur = ""
        for part in rel.split("/"):
            listing = self._listing(cur)
            key = _norm_key(part)
            if key not in listing:
                listing[key] = (part, True)
            cur = posixpath.join(cur, listing[key][0]) if cur else listing[key][0]
            if listing[key][1] and cur not in self._dirs:
                self._dirs[cur] = {}

    def lookup(self, rel: str) -> str | None:
        """Actual path of an existing entry matching ``rel`` (case-insensitively) or None."""
        real, exists = self.canonical(rel)
        return real if exists else None

    def is_dir(self, rel: str) -> bool:
        return (self.root / rel).is_dir()


def _track_context(
    t: Track, album: Album, multidisc: bool, provider: str, ext: str
) -> tpl.TemplateContext:
    return tpl.TemplateContext(
        tags=t.current_tags,
        multidisc=multidisc,
        ext=ext,
        provider=provider,
        samplerate=t.sample_rate or None,
        bitdepth=t.bit_depth or None,
        suggested_disc=t.suggested_disc,
    )


def render_output(
    template: str, ctx: tpl.TemplateContext, cfg: tpl.SanitizeConfig, ext: str
) -> tuple[str, list[str], list[str]]:
    """``(relative path with extension, errors, warnings)`` for one track."""
    errors: list[str] = []
    warnings: list[str] = []
    res = tpl.render_path(template, ctx, cfg, reserve_last=len(ext) + 1)
    segments = list(res.segments)
    for seg in segments:
        if "/" in seg or "\\" in seg or "\x00" in seg or seg in (".", ".."):
            errors.append(f"Segmento di percorso non valido: «{seg}»")
    required = [v for v in res.empty_vars if {n.strip().casefold() for n in v.split("|")} & REQUIRED_VARS]
    for v in required:
        errors.append(f"Tag obbligatorio mancante per il template: {{{v}}}")
    for v in res.sanitized_empty:
        errors.append(f"Il valore di {{{v}}} diventa vuoto dopo la sanificazione del nome")
    others = [v for v in res.empty_vars if v not in required]
    if res.dropped and others:
        errors.append(
            "Segmento di percorso vuoto perché mancano: " + ", ".join(f"{{{v}}}" for v in others)
        )
    elif others:
        warnings.append("Valori vuoti: " + ", ".join(f"{{{v}}}" for v in others))
    if not segments:
        errors.append("Il template produce un percorso vuoto")
        return "", errors, warnings
    segments[-1] = f"{segments[-1]}.{ext}"
    return "/".join(segments), errors, warnings


def _integrity_notes(status: str, message: str | None, forced: bool) -> list[str]:
    if status == "corrupt" and forced:
        return ["Forzato: la sorgente è corrotta" + (f" ({message})" if message else "")]
    if status == "unverifiable":
        return ["Sorgente non verificabile: l'MD5 dello STREAMINFO è assente"]
    if status in ("pending", "running"):
        return ["Controllo di integrità non ancora completato"]
    if status == "error":
        return ["Controllo di integrità non riuscito" + (f": {message}" if message else "")]
    return []


def disc_of(t: Track) -> int:
    return T.leading_int(T.get_first(t.current_tags, "DISCNUMBER")) or t.suggested_disc or 1


FIX_VARS = {"albumartist", "artist"}


def first_segment_vars(template: str) -> set[str] | None:
    """Variable names used by the first path segment of ``template`` (None if not simple)."""
    names: set[str] = set()
    for node in tpl.parse(template):
        if isinstance(node, tpl.Text):
            if "/" in node.text:
                return names
        elif isinstance(node, tpl.Var):
            names.update(n.casefold() for n in node.names)
        else:  # a conditional before the first "/" is too complex for the one-click fix
            return None
    return None  # no "/" at all: a single segment, nothing to split


def _split_cover_folders(folders: list[str]) -> list[str]:
    """cover.jpg targets for an album whose tracks have no common folder.

    Folders are grouped by their first segment (where a split usually starts, e.g. a differing
    artist folder); each group gets its common folder, unless that would climb more than one
    level above its shallowest folder (e.g. up to the artist folder), in which case every folder
    of the group gets its own cover.jpg.
    """
    groups: dict[str, list[str]] = {}
    for f in sorted(set(folders)):
        if f:
            groups.setdefault(f.split("/", 1)[0], []).append(f)
    out: list[str] = []
    for fs in groups.values():
        common = posixpath.commonpath(fs)
        min_depth = min(f.count("/") for f in fs)
        if common and common.count("/") >= min_depth - 1:
            out.append(common)
        else:
            out.extend(fs)
    return out


def detect_split(
    album: Album,
    name: str,
    destination: str,
    template: str,
    tracks: list[Track],
    paths: dict[int, str],
) -> AlbumSplit | None:
    """Tracks of one disc must share a folder, and the disc folders must share their parent."""
    dirs = {tid: posixpath.dirname(p) for tid, p in paths.items() if p}
    if len({*dirs.values()}) <= 1:
        return None
    by_id = {t.id: t for t in tracks}
    by_disc: dict[int, list[int]] = {}
    for tid in dirs:
        by_disc.setdefault(disc_of(by_id[tid]), []).append(tid)
    culprit_ids: set[int] = set()
    main_dirs: dict[int, str] = {}
    for disc, tids in by_disc.items():
        counts = Counter(dirs[t] for t in tids)
        main = counts.most_common(1)[0][0]
        main_dirs[disc] = main
        culprit_ids.update(t for t in tids if dirs[t] != main)
    if len(by_disc) > 1:
        parents = Counter(posixpath.dirname(d) for d in main_dirs.values())
        if len(parents) > 1:
            main_parent = parents.most_common(1)[0][0]
            for disc, tids in by_disc.items():
                if posixpath.dirname(main_dirs[disc]) != main_parent:
                    culprit_ids.update(tids)
    if not culprit_ids:
        return None
    counts = Counter(dirs.values())
    folders = [
        {"folder": d, "count": n, "main": any(dirs[t] == d and t not in culprit_ids for t in dirs)}
        for d, n in sorted(counts.items())
    ]
    culprits = [
        {
            "track_id": tid,
            "src_rel": by_id[tid].rel_path,
            "title": T.get_first(by_id[tid].current_tags, "TITLE") or "",
            "folder": dirs[tid],
        }
        for tid in sorted(culprit_ids, key=lambda i: by_id[i].position)
    ]
    first_segs = {d.split("/")[0] for d in dirs.values()}
    vars_ = first_segment_vars(template)
    fixable = bool(vars_) and vars_ <= FIX_VARS and len(first_segs) > 1
    return AlbumSplit(album.id, name, destination, folders, culprits, fixable)  # type: ignore[arg-type]


def majority_albumartist(tracks: list[Track]) -> list[str]:
    """Most common effective ``ALBUMARTIST or ARTIST`` value list among the tracks."""
    counts: Counter[tuple[str, ...]] = Counter()
    for t in tracks:
        vals = T.get_values(t.current_tags, "ALBUMARTIST") or T.get_values(t.current_tags, "ARTIST")
        if vals:
            counts[tuple(vals)] += 1
    return list(counts.most_common(1)[0][0]) if counts else []


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def make_plan(
    session: Session,
    ws: Workspace,
    settings: Settings,
    profile: ExportProfile,
    destinations: list[str],
    album_ids: list[int] | None = None,
    force_tracks: list[int] | None = None,
) -> ExportPlan:
    destinations = [d for d in DESTINATIONS if d in destinations]
    if not destinations:
        raise PlanError("Nessuna destinazione selezionata")
    cfgs = load_configs(profile)
    labels = {d: dest_label(d, cfgs[d]) for d in destinations}
    exts = {
        **EXT,
        "opus": cfgs["opus"].ext if isinstance(cfgs["opus"], OpusConfig) else "opus",
    }
    cfg = sanitize_config(session)
    plan_errors: list[str] = []
    plan_warnings: list[str] = []
    ws_dir = sources.guard_dir(settings, ws) or settings.source
    guard = dst.Guard(settings, ws_dir)
    bases: dict[str, Path] = {}
    for d in destinations:
        base, err = dst.validate_base(settings, guard, cfgs[d].base_path, d)
        if base is None:
            plan_errors.append(f"{err}.")
            continue
        problem = base_problem(base)
        if problem:
            plan_errors.append(f"La cartella base {labels[d]} ({base}) {problem}.")
            continue
        bases[d] = base

    enc: EncoderProfile | None = None
    if "opus" in destinations:
        ocfg = cfgs["opus"]
        assert isinstance(ocfg, OpusConfig)
        missing = lossy.encoder_missing(ocfg.codec)
        if missing:
            plan_errors.append(missing)
    if "mp3" in destinations:
        mp3cfg = cfgs["mp3"]
        assert isinstance(mp3cfg, Mp3Config)
        if mp3cfg.encoder_profile_id is not None:
            enc = session.get(EncoderProfile, mp3cfg.encoder_profile_id)
        if enc is None:
            plan_errors.append("Il profilo di export non ha un profilo encoder MP3 valido.")

    by_album: dict[int, list[Track]] = {}
    for t in session.exec(
        select(Track).where(Track.workspace_id == ws.id).order_by(col(Track.album_id), col(Track.position))
    ).all():
        by_album.setdefault(t.album_id, []).append(t)
    albums = [
        a
        for a in session.exec(
            select(Album).where(Album.workspace_id == ws.id).order_by(col(Album.position))
        ).all()
        if by_album.get(a.id)  # type: ignore[arg-type]
    ]
    if album_ids is not None:
        wanted = set(album_ids)
        unknown = wanted - {a.id for a in albums}
        if unknown:
            raise PlanError(f"Album sconosciuti: {sorted(unknown)}")
        albums = [a for a in albums if a.id in wanted]
    if not albums:
        raise PlanError("Nessun album da esportare")

    book = load_book(session)
    source = settings.source
    forced_ids = set(force_tracks or [])
    items: list[PlanItem] = []
    covers: list[CoverItem] = []
    extra_items: list[ExtraItem] = []
    manifest_items: list[ManifestItem] = []
    playlist_items: list[PlaylistItem] = []
    album_names: dict[int, str] = {}
    splits: list[AlbumSplit] = []
    state: list[Any] = []
    by_base: dict[Path, _DirCache] = {}
    caches = {d: by_base.setdefault(b, _DirCache(b)) for d, b in bases.items()}
    seen: dict[str, list[PlanItem]] = {}  # full output path (case-insensitive) -> items
    dir_checked: dict[str, str | None] = {}

    def full_key(d: str, rel: str) -> str:
        return _norm_key(posixpath.join(str(bases[d]), rel))

    def dir_problem(d: str, rel: str) -> str | None:
        folder = posixpath.join(str(bases[d]), posixpath.dirname(rel))
        if folder not in dir_checked:
            dir_checked[folder] = guard.dir_problem(Path(folder))
        return dir_checked[folder]

    def reserve(d: str, rel: str, errors: list[str]) -> tuple[str, bool]:
        real, there = caches[d].canonical(rel)
        caches[d].reserve(real)
        if (why := dir_problem(d, real)) is not None:
            errors.append(why)
            return real, False
        if there and caches[d].is_dir(real):
            errors.append("A destinazione esiste una cartella con questo nome")
            return real, False
        return real, there

    zip_err = sources.zip_problem(settings, ws)  # a ZIP replaced/modified after opening
    for album in albums:
        tracks = by_album[album.id]  # type: ignore[index]
        summary = album_summary(album, tracks)
        album_names[album.id] = (  # type: ignore[index]
            f"{summary['artist'] or '?'} — {summary['name'] or summary['folder_name']}"
        )
        multidisc = tpl.album_is_multidisc([(t.current_tags, t.suggested_disc) for t in tracks])
        prov = book.providers.get(album.provider_id) if album.provider_id is not None else None
        first_item = len(items)
        for t in tracks:
            # the source must be unchanged since it was loaded
            src_errors: list[str] = [zip_err] if zip_err else []
            try:
                st = sources.resolve_source(settings, t.rel_path).stat()
                if st.st_size != t.size or st.st_mtime_ns != t.mtime_ns:
                    src_errors.append("Il file sorgente è cambiato dopo il caricamento")
            except (OSError, UnsafePathError):
                src_errors.append("Il file sorgente non è più disponibile")
            for key in t.current_tags:
                try:
                    validate_key(key)
                except OverlayError:
                    src_errors.append(f"Nome tag non valido: «{key}»")
            integ = effective_status(t)
            is_forced = t.id in forced_ids and integ == "corrupt"
            state.append(
                [t.id, t.rel_path, t.size, t.mtime_ns, t.current_tags, t.current_pictures,
                 src_errors, [integ == "corrupt", is_forced]]
            )
            for d in destinations:
                ext = exts[d]
                ctx = _track_context(t, album, multidisc, prov.name if prov else "", ext)
                path, errors, warnings = render_output(cfgs[d].template, ctx, cfg, ext)
                errors = [*src_errors, *errors]
                warnings = [*warnings, *_integrity_notes(integ, t.integrity_message, is_forced)]
                if integ == "corrupt" and not is_forced:
                    errors.append(
                        "File sorgente corrotto: "
                        + (t.integrity_message or "il controllo di integrità è fallito")
                        + " (puoi forzare l'export della traccia)"
                    )
                item = PlanItem(
                    t.id, album.id, d, t.rel_path, path, errors, warnings,  # type: ignore[arg-type]
                    integrity=integ, forced=is_forced,
                )
                if path and d in bases:
                    if not errors:
                        try:
                            resolve_inside(bases[d], path)
                        except UnsafePathError as exc:
                            item.errors.append(f"Percorso di destinazione non sicuro: {exc}")
                    # the item carries the path as it really is on disk (existing casing, or the
                    # spelling another destination sharing this base path already planned)
                    real, there = caches[d].canonical(path)
                    caches[d].reserve(real)
                    item.path = real
                    seen.setdefault(full_key(d, real), []).append(item)
                    if (why := dir_problem(d, real)) is not None:
                        item.errors.append(why)
                    elif there:
                        if caches[d].is_dir(real):
                            item.errors.append("A destinazione esiste una cartella con questo nome")
                        else:
                            item.exists = True
                items.append(item)
        for d in destinations:
            sp = detect_split(
                album, album_names[album.id], d, cfgs[d].template, tracks,  # type: ignore[index]
                {i.track_id: i.path for i in items[first_item:] if i.destination == d},
            )
            if sp is not None:
                splits.append(sp)
        # cover.jpg per album folder (common parent of its track folders)
        for d in destinations:
            if not cfgs[d].cover_jpg:
                continue
            paths = [i.path for i in items[first_item:] if i.destination == d and i.path]
            folders = [posixpath.dirname(p) for p in paths]
            common = posixpath.commonpath(folders) if folders else ""
            # An album split across folders (e.g. differing artist folders, already reported as a
            # split warning) has no common folder: write one cover.jpg in each of its folders.
            targets = [common] if common else _split_cover_folders(folders)
            for folder in targets or [""]:
                ci = CoverItem(album.id, d, posixpath.join(folder, "cover.jpg") if folder else "")  # type: ignore[arg-type]
                if not folder:
                    ci.errors.append("Impossibile determinare la cartella dell'album per cover.jpg")
                elif d in caches:
                    ci.path, there = caches[d].canonical(ci.path)
                    caches[d].reserve(ci.path)
                    if (why := dir_problem(d, ci.path)) is not None:
                        ci.errors.append(why)
                    elif there:
                        ci.exists = not caches[d].is_dir(ci.path)
                        if not ci.exists:
                            ci.errors.append("A destinazione esiste una cartella chiamata cover.jpg")
                covers.append(ci)

        # extra files and manifest next to the FLAC album (DESIGN 13.7, 13.8)
        fcfg = cfgs["flac"]
        assert isinstance(fcfg, FlacConfig)
        if "flac" in destinations and (fcfg.extra_ext_set() or fcfg.manifest):
            fpaths = [i.path for i in items[first_item:] if i.destination == "flac" and i.path]
            ffolders = [posixpath.dirname(p) for p in fpaths]
            fcommon = posixpath.commonpath(ffolders) if ffolders else ""
            ftargets = [fcommon] if fcommon else _split_cover_folders(ffolders)
            skip_files: list[Path] = []
            if fcfg.cover_jpg and album.cover_file:  # already the folder cover.jpg's fallback
                with contextlib.suppress(UnsafePathError, OSError):
                    skip_files.append(sources.resolve_source(settings, album.cover_file))
            found, warns = ex.collect(settings, album, tracks, fcfg.extra_ext_set(), skip_files)
            plan_warnings.extend(f"{album_names[album.id]}: {w}" for w in warns)  # type: ignore[index]

            for folder in ftargets or [""]:
                if not folder:
                    if found:
                        extra_items.append(ExtraItem(
                            album.id, "flac", found[0].src_rel, found[0].src, found[0].size,  # type: ignore[arg-type]
                            found[0].mtime_ns, "",
                            ["Impossibile determinare la cartella dell'album per i file extra"],
                        ))
                    if fcfg.manifest:
                        manifest_items.append(ManifestItem(
                            album.id, "flac", "", "",  # type: ignore[arg-type]
                            ["Impossibile determinare la cartella dell'album per flacflow.json"],
                        ))
                    continue
                for x in found:
                    rel, err = ex.dest_name(x.sub, cfg)
                    it = ExtraItem(
                        album.id, "flac", x.src_rel, x.src, x.size, x.mtime_ns,  # type: ignore[arg-type]
                        posixpath.join(folder, rel) if rel else "",
                    )
                    if err:
                        it.errors.append(err)
                    elif "flac" in caches:
                        try:
                            resolve_inside(bases["flac"], it.path)
                        except UnsafePathError as exc:
                            it.errors.append(f"Percorso di destinazione non sicuro: {exc}")
                        it.path, it.exists = reserve("flac", it.path, it.errors)
                    extra_items.append(it)
                if fcfg.manifest:
                    mi = ManifestItem(
                        album.id, "flac", folder, posixpath.join(folder, MANIFEST_NAME)  # type: ignore[arg-type]
                    )
                    if "flac" in caches:
                        mi.path, mi.exists = reserve("flac", mi.path, mi.errors)
                    manifest_items.append(mi)

        # playlists: one <album>.m3u8 per album folder (group) of every destination that asks
        shared_first: dict[tuple[str, str], str] = {}  # (base, folder) -> first destination there
        for d in destinations:
            if not getattr(cfgs[d], "playlist", False) or d not in bases:
                continue
            dpaths = [i.path for i in items[first_item:] if i.destination == d and i.path]
            dfolders = [posixpath.dirname(p) for p in dpaths]
            dcommon = posixpath.commonpath(dfolders) if dfolders else ""
            dtargets = [dcommon] if dcommon else _split_cover_folders(dfolders)
            aname = summary["name"] or summary["folder_name"] or "playlist"
            for folder in dtargets or [""]:
                if not folder:
                    playlist_items.append(PlaylistItem(
                        album.id, d, "", "",  # type: ignore[arg-type]
                        ["Impossibile determinare la cartella dell'album per la playlist"],
                    ))
                    continue
                key = (str(bases[d]), folder)
                # two destinations writing into the same folder: the first keeps the plain name,
                # the others get their label (the playlists list different files)
                first = shared_first.setdefault(key, d)
                fname = f"{aname}.{PLAYLIST_EXT}" if first == d else f"{aname} ({labels[d]}).{PLAYLIST_EXT}"
                rel, err = ex.dest_name(fname, cfg)
                pi = PlaylistItem(
                    album.id, d, folder, posixpath.join(folder, rel) if rel else "",  # type: ignore[arg-type]
                )
                if err:
                    pi.errors.append(err)
                else:
                    try:
                        resolve_inside(bases[d], pi.path)
                    except UnsafePathError as exc:
                        pi.errors.append(f"Percorso di destinazione non sicuro: {exc}")
                    pi.path, pi.exists = reserve(d, pi.path, pi.errors)
                playlist_items.append(pi)

    # collisions (case-insensitive, across destinations: they may share a base path)
    for group in seen.values():
        if len(group) > 1:
            for it in group:
                others = [o for o in group if o is not it]
                first = others[0].src_rel + (
                    f" ({others[0].destination.upper()})" if others[0].destination != it.destination else ""
                )
                it.errors.append(
                    f"Stesso file di destinazione di {first}" + (f" (+{len(others)-1})" if len(others) > 1 else "")
                )
    cover_seen: dict[str, list[CoverItem]] = {}
    for c in covers:
        if c.path and c.destination in bases:
            cover_seen.setdefault(full_key(c.destination, c.path), []).append(c)
    for k, group in cover_seen.items():
        if len({c.album_id for c in group}) > 1:
            for c in group:
                c.errors.append("cover.jpg: più album nella stessa cartella di destinazione")
        else:  # the same album asked by both destinations: written once, by the first
            for c in group[1:]:
                c.shared = True
                c.exists = False
        if k in seen:
            for c in group:
                c.errors.append("cover.jpg coincide con il file di una traccia")

    # extras and manifests: collisions with tracks, covers and each other (case-insensitive)
    aux_seen: dict[str, list[ExtraItem | ManifestItem | PlaylistItem]] = {}
    for a in (*extra_items, *manifest_items, *playlist_items):
        if a.path and a.destination in bases:
            aux_seen.setdefault(full_key(a.destination, a.path), []).append(a)
    for k, group in aux_seen.items():
        for a in group:
            if len(group) > 1:
                a.errors.append(
                    "Stesso file di destinazione di un altro file extra, manifest o playlist"
                    if len({g.album_id for g in group}) == 1
                    else "Più album scrivono lo stesso file nella stessa cartella di destinazione"
                )
            if k in seen:
                a.errors.append("Coincide con il file di una traccia")
            if k in cover_seen:
                a.errors.append("Coincide con cover.jpg")

    # previous exports of the same tracks/albums in other paths (DESIGN 12.5)
    tracks_by_id = {t.id: t for ts in by_album.values() for t in ts}
    albums_by_id = {a.id: a for a in albums}
    planned_by_track: dict[int, dict[str, str]] = {}
    for i in items:
        if i.path and i.destination in bases:
            planned_by_track.setdefault(i.track_id, {})[i.destination] = str(bases[i.destination] / i.path)
    prev_tracks = []
    for tid, planned in planned_by_track.items():
        t = tracks_by_id[tid]
        try:
            src_path: Path | None = sources.resolve_source(settings, t.rel_path)
        except UnsafePathError:
            src_path = None
        prev_tracks.append({
            "track_id": tid, "album_id": t.album_id, "album_name": album_names[t.album_id],
            "src_rel": t.rel_path, "src_path": src_path,
            "title": T.get_first(t.current_tags, "TITLE") or "", "planned": planned,
        })
    prev_covers = []
    for c in covers:
        if c.path and not c.shared and c.destination in bases:
            prev_covers.append({
                "album_id": c.album_id, "album_name": album_names[c.album_id],
                "folder_rel": albums_by_id[c.album_id].folder_rel,
                "planned": {c.destination: str(bases[c.destination] / c.path)},
            })
    prev_aux: dict[int, dict[str, Any]] = {}
    for a in (*extra_items, *manifest_items, *playlist_items):
        if a.path and a.destination in bases:
            e = prev_aux.setdefault(a.album_id, {
                "album_id": a.album_id, "album_name": album_names[a.album_id],
                "folder_rel": albums_by_id[a.album_id].folder_rel, "planned": {},
            })
            e["planned"].setdefault(a.destination, []).append(str(bases[a.destination] / a.path))
    all_targets = [str(bases[i.destination] / i.path) for i in items if i.path and i.destination in bases]
    all_targets += [str(bases[c.destination] / c.path) for c in covers if c.path and c.destination in bases]
    all_targets += [p for e in prev_aux.values() for ps in e["planned"].values() for p in ps]
    previous = hist.find_previous(
        session, destinations, settings.allowed_roots, prev_tracks, prev_covers, aux=list(prev_aux.values()),
        source=source, workspace_rels={t.rel_path for ts in by_album.values() for t in ts},
        all_targets=all_targets,
    )
    if n := sum(1 for p in previous if p.state in ("unchanged", "modified")):
        plan_warnings.append(
            f"{n} file di export precedenti in percorsi diversi (restano dove sono, salvo scelta contraria)."
        )

    for d in destinations:
        mode = cfgs[d].replaygain
        if mode != "off":
            tag_kind = "R128_*" if d == "opus" and cfgs[d].codec == "opus" else "ReplayGain"  # type: ignore[attr-defined]
            plan_warnings.append(
                f"ReplayGain {'traccia + album' if mode == 'album' else 'traccia'} attivo per {labels[d]}: "
                f"i tag {tag_kind} dell'overlay vengono sostituiti da quelli calcolati"
                + (" (l'album è quello del workspace, con tutte le sue tracce)." if mode == "album" else ".")
            )

    duplicates = find_duplicates(session, settings, by_album, albums, album_names)
    plan_warnings.extend(d["warning"] for d in duplicates)

    by_integrity: dict[str, set[int]] = {}
    for i in items:
        by_integrity.setdefault(i.integrity, set()).add(i.track_id)
    if n := len(by_integrity.get("unverifiable", set())):
        plan_warnings.append(f"{n} tracce sorgente non verificabili (MD5 dello STREAMINFO assente).")
    if n := len(by_integrity.get("pending", set()) | by_integrity.get("running", set())):
        plan_warnings.append(f"Controllo di integrità non ancora completato per {n} tracce.")
    if n := len(by_integrity.get("error", set())):
        plan_warnings.append(f"Controllo di integrità non riuscito per {n} tracce.")
    if n := len({i.track_id for i in items if i.forced}):
        plan_warnings.append(f"{n} tracce corrotte esportate su richiesta (forzate).")

    token = _digest(
        {
            "profile": [profile.id, profile.flac, profile.mp3, profile.opus],
            "enc": None
            if enc is None
            else [enc.id, enc.mode, enc.vbr_quality, enc.min_bitrate, enc.max_bitrate,
                  enc.bitrate, enc.crc, enc.id3_version, enc.id3v1],
            "repl": cfg.replacements,
            "dest": destinations,
            "bases": {d: str(b) for d, b in bases.items()},
            "albums": [a.id for a in albums],
            "tracks": state,
            "items": [[i.track_id, i.destination, i.path, i.exists, i.errors] for i in items],
            "covers": [[c.album_id, c.destination, c.path, c.exists, c.errors, c.shared] for c in covers],
            "extras": [[e.album_id, e.src_rel, e.size, e.mtime_ns, e.path, e.exists, e.errors]
                       for e in extra_items],
            "manifests": [[m.album_id, m.path, m.exists, m.errors] for m in manifest_items],
            "playlists": [[m.album_id, m.destination, m.path, m.exists, m.errors] for m in playlist_items],
            "errors": plan_errors,
            "previous": [[p.history_id, p.new_path, p.state, p.match] for p in previous],
        }
    )
    return ExportPlan(
        profile.id,  # type: ignore[arg-type]
        profile.name,
        destinations,
        [a.id for a in albums],  # type: ignore[misc]
        items,
        covers,
        plan_errors,
        plan_warnings,
        token,
        album_names,
        splits,
        previous,
        bases,
        extra_items,
        manifest_items,
        playlist_items,
        labels,
        duplicates,
    )


# ------------------------------------------------------------------ duplicate purchase (13.10)


def find_duplicates(
    session: Session,
    settings: Settings,
    by_album: dict[int, list[Track]],
    albums: list[Album],
    album_names: dict[int, str],
) -> list[dict[str, Any]]:
    """Possible repeated purchases: tracks whose audio MD5 was already exported from ANOTHER
    source path. Never blocking; one entry per (workspace album, previous source album)."""
    hits = dup.duplicate_purchases(
        session, settings, {a.id: by_album[a.id] for a in albums}  # type: ignore[misc]
    )
    out: list[dict[str, Any]] = []
    for aid, groups in hits.items():
        for g in groups:
            n = g["tracks"]
            who = " — ".join(x for x in (g["album_artist"], g["album_title"]) if x) or g["folder"] or "?"
            when = g["at"][:10] if g.get("at") else "?"
            d, m, y = (when[8:10], when[5:7], when[0:4]) if len(when) == 10 else ("?", "?", "?")
            out.append({
                **g, "album_id": aid, "album_name": album_names.get(aid, ""),
                "warning": (
                    f"Possibile acquisto doppio: {n} {'traccia già esportata' if n == 1 else 'tracce già esportate'} "
                    f"da «{who}» il {d}/{m}/{y} (sorgente «{g['folder']}»)."
                ),
            })
    return out
