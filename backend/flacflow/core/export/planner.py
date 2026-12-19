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
from ...i18n import LocalizedError, Msg, error_msg
from ...settings import Settings
from .. import history, sources, tiers
from .. import lossy as L
from .. import tags as T
from .. import template as tpl
from ..integrity import effective_status
from ..intl_compose import DEFAULT_FORMAT, IntlMode, original_conflicts, primary_tags
from ..overlay import OverlayError, validate_key
from ..paths import UnsafePathError, resolve_inside
from ..providers import load_book
from ..scan import SOURCE_EXTS
from ..summary import album_summary, source_kind, source_summary
from . import audition, flac_lite
from . import checksums as cks
from . import destinations as dst
from . import extras as ex
from . import lossy_encoder as lossy
from . import targets as portable
from .lrc import lrc_text
from .profiles import (
    DESTINATIONS,
    LRC_EXT,
    MANIFEST_NAME,
    PLAYLIST_EXT,
    DestinationConfig,
    FlacConfig,
    Mp3Config,
    OpusConfig,
    dest_label,
    get_intl_format,
    load_configs,
    sanitize_config,
)

REQUIRED_VARS = {"title", "track"}  # an empty value for these is always an error
ALBUM_FOLDER_VARS = {"album", "album_orig", "album_intl", "albumsort", "musicbrainz_albumid"}
DISC_FOLDER_VARS = {"disc", "discnumber", "disctotal", "totaldiscs"}


EXT = {"flac": "flac", "mp3": "mp3", "flac_lite": "flac"}  # the Opus/AAC extension depends on the profile's codec


class PlanError(LocalizedError):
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
    lossy: bool = False  # a lossy source copied as it is, tags and cover rewritten (DESIGN 18.15)
    duration: float = 0
    channels: int = 0
    audition_encoded: bool = False
    usb: dict[str, Any] | None = None

    def view(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "lossy": self.lossy,
            "integrity": self.integrity,
            "forced": self.forced,
            "album_id": self.album_id,
            "destination": self.destination,
            "src_rel": self.src_rel,
            "path": self.path,
            "errors": self.errors,
            "warnings": self.warnings,
            "exists": self.exists,
            "duration": self.duration,
            "channels": self.channels,
            "audition_encoded": self.audition_encoded,
            **({"usb": self.usb} if self.usb is not None else {}),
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
    artwork: dict[str, Any] | None = None

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
            "shared": self.shared,
            **({"artwork": self.artwork} if self.artwork is not None else {}),
        }


@dataclass
class ExtraItem:
    """A file copied next to the album (DESIGN 13.7)."""

    album_id: int
    destination: str
    src_rel: str  # identity of the source file
    src: Path | None
    size: int
    mtime_ns: int
    path: str  # relative to the destination base path
    errors: list[str] = field(default_factory=list)
    exists: bool = False
    notes: dict[str, str] | None = None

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
class LrcItem:
    """``<track file stem>.lrc`` next to a track that has synced lyrics (DESIGN 18.1). The text is
    read from the track's ``SYNCEDLYRICS`` when the run starts (the plan digest covers the tags)."""

    track_id: int
    album_id: int
    destination: str
    path: str
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
        }


@dataclass
class ChecksumItem:
    """``<album folder>.ffp`` / ``.md5`` of one album folder of a destination (DESIGN 17.9)."""

    album_id: int
    destination: str
    folder: str  # relative to the base path
    path: str
    fmt: str  # ffp | md5
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "fmt": self.fmt,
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
            "hint": Msg("plan.split_hint"),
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
    bases: dict[str, Path] = field(default_factory=dict)  # destination -> effective base path
    extras: list[ExtraItem] = field(default_factory=list)
    manifests: list[ManifestItem] = field(default_factory=list)
    playlists: list[PlaylistItem] = field(default_factory=list)
    checksums: list[ChecksumItem] = field(default_factory=list)
    lrcs: list[LrcItem] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)  # destination -> "FLAC" / "MP3" / "Opus" / "AAC"
    notes: list[Any] = field(default_factory=list)  # informational lines: never stop automatic mode
    # albums with lossy files (DESIGN 18.15): album id -> {kind, summary, exported: [dest], skipped: [dest]}
    lossy_albums: dict[int, dict[str, Any]] = field(default_factory=dict)

    recovery_signature: str = ""
    space: dict = field(default_factory=dict)
    album_folder_suffixes: dict[int, str] = field(default_factory=dict)
    edition_folders: dict[int, dict[str, list[str]]] = field(default_factory=dict)

    recovery_bytes: int = 0
    existing_signatures: dict[str, str] = field(default_factory=dict)

    def matches_inspection(self, token: str) -> bool:
        # Read-only audits examine the latest contents of the same planned paths.
        return len(token) == len(self.token) and token[:32] == self.token[:32]

    def target_paths(self) -> list[str]:
        """Absolute path of every file this plan writes or would write (all destinations, shared
        and already-existing ones included)."""
        out = [str(self.bases[i.destination] / i.path) for i in self.items if i.path and i.destination in self.bases]
        out += [str(self.bases[c.destination] / c.path) for c in self.covers if c.path and c.destination in self.bases]
        out += [str(self.bases[e.destination] / e.path) for e in (*self.extras, *self.manifests, *self.playlists, *self.checksums, *self.lrcs)
                if e.path and e.destination in self.bases]
        return out

    @property
    def error_count(self) -> int:
        return (
            len(self.errors)
            + sum(1 for i in self.items if i.errors)
            + sum(1 for c in self.covers if c.errors)
            + sum(1 for e in (*self.extras, *self.manifests, *self.playlists, *self.checksums, *self.lrcs) if e.errors)
        )

    @property
    def existing_count(self) -> int:
        return (
            sum(1 for i in self.items if i.exists)
            + sum(1 for c in self.covers if c.exists and not c.shared)
            + sum(1 for e in (*self.extras, *self.manifests, *self.playlists, *self.checksums, *self.lrcs) if e.exists)
        )

    def view(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "space": self.space,
            "profile_id": self.profile_id,
            "profile_name": self.profile_name,
            "destinations": self.destinations,
            "bases": {d: str(p) for d, p in self.bases.items()},
            "album_ids": self.album_ids,
            "album_folder_suffixes": self.album_folder_suffixes,
            "edition_folders": self.edition_folders,
            "albums": {str(k): v for k, v in self.albums.items()},
            "errors": self.errors,
            "warnings": self.warnings,
            "warning_tiers": [tiers.plan_tier(w) for w in self.warnings],
            "tiers": tiers.plan_tiers(
                error_count=self.error_count,
                split_albums=len({x.album_id for x in self.splits}),
                existing=self.existing_count > 0,
                warnings=self.warnings,
            ),
            "notes": self.notes,
            "error_count": self.error_count,
            "existing_count": self.existing_count,
            "splits": [x.view() for x in self.splits],
            "item_count": len(self.items),
            "items": [i.view() for i in self.items],
            "covers": [c.view() for c in self.covers],
            "extras": [e.view() for e in self.extras],
            "manifests": [m.view() for m in self.manifests],
            "playlists": [m.view() for m in self.playlists],
            "checksums": [m.view() for m in self.checksums],
            "lrcs": [m.view() for m in self.lrcs],
            "labels": self.labels,
            "lossy_albums": {str(k): v for k, v in self.lossy_albums.items()},
            "ok": self.error_count == 0,
        }


def _norm_key(path: str) -> str:
    """Collision key: SMB is case-insensitive (and macOS normalizes unicode)."""
    return unicodedata.normalize("NFC", path).casefold()


def base_problem(root: Path) -> Msg | None:
    """Why files cannot be written under ``root`` (None if they can).

    A missing root is fine when its nearest existing ancestor is writable (it gets created).
    """
    cur = root
    while not cur.exists():
        if cur.parent == cur:
            return Msg("path.missing")
        cur = cur.parent
    if not cur.is_dir():
        return Msg("path.not_dir")
    if not os.access(cur, os.W_OK | os.X_OK):
        # the folder must be created inside a read-only parent (e.g. /export/phone when only
        # /export/flac and /export/mp3 are mounted): name the parent, it is the one to fix
        return Msg("path.parent_not_writable", parent=str(cur)) if cur != root else Msg("path.not_writable")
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
    t: Track, album: Album, multidisc: bool, provider: str, ext: str, intl_mode: IntlMode = "off", intl_format: str = DEFAULT_FORMAT
) -> tpl.TemplateContext:
    """Use the destination's primary names and preserve explicit original and international variables."""
    tags = primary_tags(t.current_tags, intl_mode, intl_format)
    return tpl.TemplateContext(
        orig_tags=t.current_tags,
        tags=tags,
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
    return _output_path(tpl.render_path(template, ctx, cfg, reserve_last=len(ext) + 1), ext)


def _output_path(res: tpl.PathResult, ext: str) -> tuple[str, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    segments = list(res.segments)
    for seg in segments:
        if "/" in seg or "\\" in seg or "\x00" in seg or seg in (".", ".."):
            errors.append(Msg("plan.invalid_segment", segment=seg))
    required = [v for v in res.empty_vars if {n.strip().casefold() for n in v.split("|")} & REQUIRED_VARS]
    for v in required:
        errors.append(Msg("plan.missing_tag", var=v))
    for v in res.sanitized_empty:
        errors.append(Msg("plan.empty_after_sanitize", var=v))
    others = [v for v in res.empty_vars if v not in required]
    if res.dropped and others:
        errors.append(Msg("plan.empty_segment", vars=", ".join(f"{{{v}}}" for v in others)))
    elif others:
        warnings.append(Msg("plan.empty_values", vars=", ".join(f"{{{v}}}" for v in others)))
    if not segments:
        errors.append(Msg("plan.empty_path"))
        return "", errors, warnings
    segments[-1] = f"{segments[-1]}.{ext}"
    return "/".join(segments), errors, warnings


def _album_folder_depth(rendered: tpl.PathResult) -> int:
    """The album folder's depth, or zero for a template that puts audio in shared folders."""
    folders = rendered.segment_vars[:-1]
    if not any(names & ALBUM_FOLDER_VARS for names in folders):
        return 0
    depth = len(folders)
    while folders[depth - 1] and folders[depth - 1] <= DISC_FOLDER_VARS:
        depth -= 1
    return depth


def _unplanned_audio(folder: Path, planned: set[str]) -> Path | None:
    """An example audio file outside the plan. Inspect names only, without following subfolder links."""
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(names):
            if name.startswith(".") or Path(name).suffix.lower() not in SOURCE_EXTS:
                continue
            path = Path(root) / name
            if _norm_key(str(path)) not in planned and not path.is_symlink():
                return path.relative_to(folder)
    return None


def _integrity_notes(status: str, message: Any, forced: bool) -> list[Msg]:
    if status == "corrupt" and forced:
        return [Msg("plan.note_forced_detail", message=message) if message else Msg("plan.note_forced")]
    if status == "unverifiable":
        return [Msg("plan.note_unverifiable")]
    if status in ("pending", "running"):
        return [Msg("plan.note_pending")]
    if status == "error":
        return [Msg("plan.note_error_detail", message=message) if message else Msg("plan.note_error")]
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


def _edition_suffix(
    template: str, contexts: list[tpl.TemplateContext], cfg: tpl.SanitizeConfig,
) -> tuple[str, Msg | None]:
    """Evaluate the album's suffix using the same values and sanitization as the destination."""
    suffixes: set[str] = set()
    for ctx in contexts:
        try:
            rendered = tpl.render_path(template, ctx, cfg)
        except tpl.TemplateError as exc:
            return "", Msg("plan.edition_template", error=error_msg(exc))
        if rendered.empty_vars:
            return "", Msg("plan.edition_missing", vars=", ".join(rendered.empty_vars))
        if (rendered.dropped or len(rendered.segments) != 1
                or rendered.sanitized_empty or any(c in rendered.path for c in "/\\\x00")):
            return "", Msg("plan.edition_segment")
        suffixes.add(rendered.path)
    if len(suffixes) != 1:
        return "", Msg("plan.edition_inconsistent")
    return suffixes.pop(), None


def _apply_edition_suffix(
    path: str, depth: int, album_name: str, suffix: str, cfg: tpl.SanitizeConfig,
) -> tuple[str, int, Msg | None]:
    """Append a suffix to the existing album segment, or add an album folder to a flat layout."""
    segments = path.split("/")
    prefix = segments[depth - 1] if depth else album_name
    limit = cfg.max_bytes - len(suffix.encode()) - 1
    stem = tpl.truncate_bytes(prefix, max(0, limit)).rstrip(" ." if cfg.strip_trailing_dots else " ")
    if not stem.strip(" ."):
        return path, depth, Msg("plan.edition_too_long")
    segment = f"{stem} {suffix}"
    if depth:
        segments[depth - 1] = segment
    else:
        segments.insert(0, segment)
        depth = 1
    return "/".join(segments), depth, None


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def _previous_paths(
    session: Session, tracks: list[Track], items: list[PlanItem], bases: dict[str, Path],
) -> list[Msg]:
    """One example per album and destination when translated names could create a second copy."""
    translated = {t.rel_path: t.size for t in tracks if any(T.is_intl_key(k) for k in t.current_tags)}
    planned = {(i.src_rel, i.destination): i for i in items
               if i.src_rel in translated and i.path and not i.exists and not i.errors and i.destination in bases}
    sources = sorted({src for src, _ in planned})
    warnings: dict[tuple[int, str], Msg] = {}
    for old in history.previous_exports(session, sources):
        item = planned.get((old.src_rel, old.destination))
        if not item or (item.album_id, item.destination) in warnings or old.src_size != translated[old.src_rel]:
            continue
        base = bases[item.destination]
        if str(base) != old.base_path or _norm_key(str(base / item.path)) == _norm_key(old.dest_path):
            continue
        try:
            path = resolve_inside(base, Path(old.dest_path).relative_to(base).as_posix())
            stat = path.stat()
        except (OSError, ValueError, UnsafePathError, RuntimeError):
            continue
        if (stat.st_size, stat.st_mtime_ns) == (old.size, old.mtime_ns):
            warnings[item.album_id, item.destination] = Msg(
                "plan.previous_intl_path", old=old.dest_path, new=str(base / item.path),
            )
    return list(warnings.values())



def _selected_albums(
    session: Session, ws: Workspace, album_ids: list[int] | None, projected_tracks: dict[int, Track] | None,
) -> tuple[list[Album], dict[int, list[Track]]]:
    by_album: dict[int, list[Track]] = {}
    for t in session.exec(
        select(Track).where(Track.workspace_id == ws.id).order_by(col(Track.album_id), col(Track.position))
    ).all():
        projected = (projected_tracks or {}).get(t.id, t)
        by_album.setdefault(t.album_id, []).append(projected)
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
            raise PlanError(Msg("plan.unknown_albums", ids=str(sorted(unknown))))
        albums = [a for a in albums if a.id in wanted]
    if not albums:
        raise PlanError(Msg("plan.no_albums"))
    return albums, by_album


def _check_folders(
    session: Session, plan: ExportPlan, albums: list[Album], all_tracks: list[Track],
    album_folders: dict[str, tuple[Path, set[int]]],
) -> list[Msg]:
    # An album folder can collide even when all track filenames differ.
    album_sources = {a.id: a.folder_rel for a in albums}
    existing_tracks = {
        _norm_key(str((plan.bases[i.destination] / i.path).resolve()))
        for i in plan.items if i.exists
    }
    folder_warnings = []
    for folder, ids in album_folders.values():
        if len(ids) > 1:
            plan.errors.append(Msg(
                "plan.shared_album_folder",
                path=folder,
                albums=", ".join(f"{plan.albums[i]} ({album_sources[i]})" for i in sorted(ids)),
            ))
        elif (example := _unplanned_audio(folder, existing_tracks)) is not None:
            folder_warnings.append(Msg("plan.unplanned_folder_audio", path=folder, file=example))
    folder_warnings.extend(_previous_paths(session, all_tracks, plan.items, plan.bases))
    plan.warnings.extend(folder_warnings)
    return folder_warnings


def _check_collisions(
    plan: ExportPlan, cfgs: dict[str, DestinationConfig], seen: dict[str, list[PlanItem]],
) -> None:
    # collisions (case-insensitive, across destinations: they may share a base path)
    for group in seen.values():
        if len(group) > 1:
            for it in group:
                others = [o for o in group if o is not it]
                first: Any = others[0].src_rel
                if others[0].destination != it.destination:
                    first = Msg("plan.file_of", file=first, label=dest_label(others[0].destination, cfgs[others[0].destination]))
                it.errors.append(
                    Msg("plan.same_dest_more", first=first, more=len(others) - 1)
                    if len(others) > 1 else Msg("plan.same_dest", first=first)
                )
    cover_seen: dict[str, list[CoverItem]] = {}
    for c in plan.covers:
        if c.path and c.destination in plan.bases:
            cover_seen.setdefault(_output_key(plan.bases, c.destination, c.path), []).append(c)
    for k, group in cover_seen.items():
        if len({c.album_id for c in group}) > 1:
            for c in group:
                c.errors.append(Msg("plan.cover_multi_album"))
        elif (any(cfgs[c.destination].usb or cfgs[c.destination].folder_cover for c in group)
              and len({cfgs[c.destination].folder_options() for c in group}) > 1):
            for c in group:
                c.errors.append(Msg("plan.folder_conflict"))
        else:  # the same album asked by both destinations: written once, by the first
            for c in group[1:]:
                c.shared = True
                c.exists = False
        if k in seen:
            for c in group:
                c.errors.append(Msg("plan.cover_clash_track"))

    # extras and manifests: collisions with tracks, covers and each other (case-insensitive)
    aux_seen: dict[str, list[ExtraItem | ManifestItem | PlaylistItem | ChecksumItem | LrcItem]] = {}
    for a in (*plan.extras, *plan.manifests, *plan.playlists, *plan.checksums, *plan.lrcs):
        if a.path and a.destination in plan.bases:
            aux_seen.setdefault(_output_key(plan.bases, a.destination, a.path), []).append(a)
    for k, group in aux_seen.items():
        for a in group:
            if len(group) > 1:
                a.errors.append(
                    Msg("plan.extra_same_dest")
                    if len({g.album_id for g in group}) == 1
                    else Msg("plan.extra_multi_album")
                )
            if k in seen:
                a.errors.append(Msg("plan.clash_track"))
            if k in cover_seen:
                a.errors.append(Msg("plan.clash_cover"))


def _encoding_warnings(plan: ExportPlan, cfgs: dict[str, DestinationConfig], all_tracks: list[Track]) -> None:
    measured = {(i.destination) for i in plan.items if not i.lossy}  # a lossy copy keeps the source's own gain tags
    for d in plan.destinations:
        mode = cfgs[d].replaygain
        if mode != "off" and d in measured:
            tag_kind = "R128_*" if d == "opus" and cfgs[d].codec == "opus" else "ReplayGain"  # type: ignore[attr-defined]
            plan.warnings.append(
                Msg("plan.replaygain_album" if mode == "album" else "plan.replaygain_track", label=plan.labels[d], tags=tag_kind)
            )

    # destinations that cap rate / depth: Reduced FLAC and ALAC with limits (same decision code)
    capped: list[tuple[str, Any]] = []
    if "flac_lite" in plan.destinations:
        capped.append(("flac_lite", cfgs["flac_lite"]))
    if "opus" in plan.destinations and isinstance(cfgs["opus"], OpusConfig) and cfgs["opus"].lossless:
        capped.append(("opus", cfgs["opus"]))
    for d, ccfg in capped:
        counts: Counter[str] = Counter()
        n_pass = 0
        written = {i.track_id for i in plan.items if i.destination == d}  # (a lossy album is skipped here)
        for t in all_tracks:
            if t.id not in written:
                continue
            dec = flac_lite.decide(ccfg, t.sample_rate, t.bit_depth)
            if dec.convert:
                counts[dec.describe(t.sample_rate, t.bit_depth)] += 1
            else:
                n_pass += 1
        if counts:
            plan.warnings.append(
                Msg("plan.lite_reduced", label=plan.labels[d], n=sum(counts.values()),
                    detail="; ".join(f"{n} × {k}" for k, n in counts.most_common()), rest=n_pass)
            )


def _integrity_messages(plan: ExportPlan, cfgs: dict[str, DestinationConfig], all_tracks: list[Track]) -> None:
    by_integrity: dict[str, set[int]] = {}
    for i in plan.items:
        by_integrity.setdefault(i.integrity, set()).add(i.track_id)
    # source without STREAMINFO MD5 is a fact about the source, not a warning: an info note says
    # whether the export computes it (lossless re-encode) or leaves the files unverifiable
    if unverifiable := by_integrity.get("unverifiable", set()):
        lite_ok = {t.id for t in all_tracks if "flac_lite" in cfgs and flac_lite.decide(
            cfgs["flac_lite"], t.sample_rate, t.bit_depth).convert}  # type: ignore[arg-type]
        filled: set[int] = set()
        for i in plan.items:
            if i.track_id not in unverifiable:
                continue
            if i.destination == "flac" and cfgs["flac"].fill_md5 or i.destination == "flac_lite" and (i.track_id in lite_ok or cfgs["flac_lite"].fill_md5):  # type: ignore[attr-defined]
                filled.add(i.track_id)
        if filled:
            plan.notes.append(Msg("plan.md5_fill_n", n=len(filled)))
        if rest := len(unverifiable - filled):
            plan.notes.append(Msg("plan.md5_missing_n", n=rest))
    if n := len(by_integrity.get("pending", set()) | by_integrity.get("running", set())):
        plan.warnings.append(Msg("plan.integrity_pending_n", n=n))
    if n := len(by_integrity.get("error", set())):
        plan.warnings.append(Msg("plan.integrity_error_n", n=n))
    if n := len({i.track_id for i in plan.items if i.forced}):
        plan.warnings.append(Msg("plan.forced_n", n=n))


def _portable_warnings(
    plan: ExportPlan, cfgs: dict[str, DestinationConfig], target_preview: portable.TargetPreview,
) -> None:
    for auxiliary in [*plan.covers, *plan.extras, *plan.manifests, *plan.playlists, *plan.checksums, *plan.lrcs]:
        if (usb := cfgs[auxiliary.destination].usb) and auxiliary.path:
            target_preview.record(auxiliary.destination, auxiliary.path, portable.path_issues(auxiliary.path, usb))
    plan.warnings.extend(target_preview.warnings(plan.labels))
    for d in plan.destinations:
        if cfgs[d].usb and not cfgs[d].verify:
            plan.warnings.append(Msg("plan.usb_unverified", label=plan.labels[d]))


def _recovery_signature(
    plan: ExportPlan, profile: ExportProfile, enc: EncoderProfile | None, cfg: tpl.SanitizeConfig,
    intl_format: str, cfgs: dict[str, DestinationConfig], state: list[Any],
) -> str:
    """Keep the saved plan independent of files that may already have been written on retry."""
    return _digest(
        {
            "profile": [profile.id, profile.flac, profile.mp3, profile.opus, profile.flac_lite],
            "enc": None
            if enc is None
            else [enc.id, enc.mode, enc.vbr_quality, enc.min_bitrate, enc.max_bitrate,
                  enc.bitrate, enc.crc, enc.id3_version, enc.id3v1],
            "repl": cfg.signature(),
            "intl_format": intl_format,
            "dest": plan.destinations,
            "bases": {d: str(b) for d, b in plan.bases.items()},
            "albums": plan.album_ids,
            "tracks": state,
            **({"artwork": [[i.usb for i in plan.items], [c.artwork for c in plan.covers]]}
               if any(cfgs[d].usb or cfgs[d].folder_cover for d in plan.destinations) else {}),
            "items": [[i.track_id, i.destination, i.path, i.errors] for i in plan.items],
            "covers": [[c.album_id, c.destination, c.path, c.errors, c.shared] for c in plan.covers],
            "extras": [[e.album_id, e.src_rel, e.size, e.mtime_ns, e.path, e.errors, *([_digest(e.notes)] if e.notes else [])]
                       for e in plan.extras],
            "manifests": [[m.album_id, m.path, m.errors] for m in plan.manifests],
            "playlists": [[m.album_id, m.destination, m.path, m.errors] for m in plan.playlists],
            "checksums": [[m.album_id, m.destination, m.path, m.fmt, m.errors] for m in plan.checksums],
            "lrcs": [[m.track_id, m.destination, m.path, m.errors] for m in plan.lrcs],
            "errors": plan.errors,
            **({"album_folder_suffixes": plan.album_folder_suffixes} if plan.album_folder_suffixes else {}),
        }
    )


def _bind_approval(session: Session, plan: ExportPlan, folder_warnings: list[Msg]) -> None:
    outputs = [*plan.items, *plan.covers, *plan.extras, *plan.manifests, *plan.playlists, *plan.checksums, *plan.lrcs]
    plan.token = _digest([plan.recovery_signature, [output.exists for output in outputs], folder_warnings])
    # Bind overwrite approval to the existing files shown in the preview.
    # Recovery runs use recovery_signature independently of these snapshots.
    if plan.existing_count and not plan.error_count:
        from ..activity import retention
        from ..library_media import file_signature

        existing = plan.existing_signatures
        for output in outputs:
            if output.exists and output.path and output.destination in plan.bases:
                path = plan.bases[output.destination] / output.path
                if str(path) in existing:
                    continue
                try:
                    info = path.lstat()
                except OSError:
                    continue
                existing[str(path)] = file_signature(info)
                plan.recovery_bytes += info.st_size
        # Keep the 64-character API format. Each half carries 128 bits.
        plan.token = plan.token[:32] + _digest([existing, retention(session)])[:32]


def _output_key(bases: dict[str, Path], d: str, rel: str) -> str:
    return _norm_key(posixpath.join(str(bases[d]), rel))


def make_plan(
    session: Session,
    ws: Workspace,
    settings: Settings,
    profile: ExportProfile,
    destinations: list[str],
    album_ids: list[int] | None = None,
    force_tracks: list[int] | None = None,
    *,
    projected_tracks: dict[int, Track] | None = None,
    projected_providers: dict[int, int] | None = None,
    album_folder_suffixes: dict[int, str] | None = None,
    include_space: bool = False,
) -> ExportPlan:
    destinations = [d for d in DESTINATIONS if d in destinations]
    if not destinations:
        raise PlanError(Msg("plan.no_destination"))
    cfgs = load_configs(profile)
    labels = {d: dest_label(d, cfgs[d]) for d in destinations}
    exts = {
        **EXT,
        "opus": cfgs["opus"].ext if isinstance(cfgs["opus"], OpusConfig) else "opus",
    }
    cfg = sanitize_config(session)
    intl_format = get_intl_format(session)
    target_preview = portable.TargetPreview(session, settings)
    plan_errors: list[str] = []
    plan_warnings: list[str] = []
    ws_dir = sources.guard_dir(settings, ws) or settings.source
    guard = dst.Guard(settings, ws_dir)
    bases: dict[str, Path] = {}
    for d in destinations:
        base, err = dst.validate_base(settings, guard, cfgs[d].base_path, d)
        if base is None:
            plan_errors.append(Msg("plan.sentence", text=err))
            continue
        problem = base_problem(base)
        if problem:
            plan_errors.append(Msg("plan.base_problem", label=labels[d], path=base, problem=problem))
            continue
        bases[d] = base

    plan_errors.extend(dst.nested_problems(bases, labels))

    enc: EncoderProfile | None = None
    if "opus" in destinations:
        ocfg = cfgs["opus"]
        assert isinstance(ocfg, OpusConfig)
        missing = lossy.encoder_missing(ocfg.codec)
        if missing:
            plan_errors.append(missing)
    if "flac_lite" in destinations and (missing := flac_lite.lite_problem()):
        plan_errors.append(missing)
    if "mp3" in destinations:
        mp3cfg = cfgs["mp3"]
        assert isinstance(mp3cfg, Mp3Config)
        if mp3cfg.encoder_profile_id is not None:
            enc = session.get(EncoderProfile, mp3cfg.encoder_profile_id)
        if enc is None:
            plan_errors.append(Msg("plan.no_mp3_encoder"))
        elif not mp3cfg.supports_artist_mode(enc.id3_version):
            raise PlanError(Msg("profile.artist_requires_v24"))

    albums, by_album = _selected_albums(session, ws, album_ids, projected_tracks)
    all_tracks = [t for a in albums for t in by_album[a.id]]  # type: ignore[index]
    suffixes = {
        a.id: suffix for a in albums
        if (suffix := (album_folder_suffixes or {}).get(a.id, "").strip())
    }
    edition_paths: dict[int, dict[str, set[str]]] = {}

    book = load_book(session)
    forced_ids = set(force_tracks or [])
    plan = ExportPlan(
        profile_id=profile.id, profile_name=profile.name, destinations=destinations,
        album_ids=[a.id for a in albums], items=[], covers=[], errors=plan_errors,
        warnings=plan_warnings, token="", labels=labels, bases=bases, album_folder_suffixes=suffixes,
    )
    plan_notes_lossy: list[Msg] = []
    state: list[Any] = []
    by_base: dict[Path, _DirCache] = {}
    caches = {d: by_base.setdefault(b, _DirCache(b)) for d, b in bases.items()}
    seen: dict[str, list[PlanItem]] = {}  # full output path (case-insensitive) -> items
    album_folders: dict[str, tuple[Path, set[int]]] = {}
    resolved_folders: dict[Path, Path] = {}
    dir_checked: dict[str, str | None] = {}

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
            errors.append(Msg("plan.dir_at_dest"))
            return real, False
        return real, there

    from ..paths import split_staged_rel

    problems = sources.mount_problems(settings, ws)
    zip_err = sources.zip_problem(settings, ws)  # a ZIP replaced/modified after opening
    for album in albums:
        tracks = by_album[album.id]  # type: ignore[index]
        summary = album_summary(album, tracks)
        plan.albums[album.id] = (  # type: ignore[index]
            f"{summary['artist'] or '?'} — {summary['name'] or summary['folder_name']}"
        )
        multidisc = tpl.album_is_multidisc([(t.current_tags, t.suggested_disc) for t in tracks])
        provider_id = (projected_providers or {}).get(album.id, album.provider_id)
        prov = book.providers.get(provider_id) if provider_id is not None else None
        first_item = len(plan.items)
        # lossy sources are never re-encoded (DESIGN 18.15): the album (a mixed one counts as lossy, the stricter
        # rule) goes only to the destinations of the same format; every other one is skipped with a note
        lossy_tracks = [t for t in tracks if t.lossy]
        skipped: set[str] = set()
        if lossy_tracks:
            for d in plan.destinations:
                dcodec = cfgs[d].codec if isinstance(cfgs[d], OpusConfig) else None
                if not all(L.destination_ok(t.codec, d, dcodec) for t in lossy_tracks):
                    skipped.add(d)
            summ_txt = source_summary(tracks)
            for d in plan.destinations:
                if d in skipped:
                    plan_notes_lossy.append(Msg("plan.lossy_no_reencode", album=plan.albums[album.id], label=plan.labels[d]))  # type: ignore[index]
                else:
                    plan_notes_lossy.append(Msg(
                        "plan.lossy_copied", album=plan.albums[album.id], label=plan.labels[d],  # type: ignore[index]
                        format=summ_txt if isinstance(summ_txt, str) else "",
                    ))
            plan.lossy_albums[album.id] = {  # type: ignore[index]
                "kind": source_kind(tracks),
                "summary": summ_txt if isinstance(summ_txt, str) else "",
                "exported": [d for d in plan.destinations if d not in skipped],
                "skipped": [d for d in plan.destinations if d in skipped],
            }
        active = [d for d in plan.destinations if d not in skipped]
        missing_cover = sum(not t.current_pictures for t in tracks)
        if active and 0 < missing_cover < len(tracks):
            plan.warnings.append(Msg("plan.partial_cover", album=summary["name"], n=missing_cover * len(active)))
        provider = prov.name if prov else ""
        suffix_template = plan.album_folder_suffixes.get(album.id)
        suffix_by_dest: dict[str, tuple[str, Msg | None]] = {}
        if suffix_template:
            for d in active:
                contexts = [
                    _track_context(t, album, multidisc, provider, exts[d], cfgs[d].intl_titles, intl_format)
                    for t in tracks
                ]
                suffix_by_dest[d] = _edition_suffix(suffix_template, contexts, cfg)
        for t in tracks:
            # the source must be unchanged since it was loaded
            archive = split_staged_rel(t.rel_path)
            problem = problems.get(archive[0]) if archive and ws.mounts else zip_err
            src_errors: list[str] = [problem] if problem else []
            try:
                st = sources.resolve_source(settings, t.rel_path).stat()
                if st.st_size != t.size or st.st_mtime_ns != t.mtime_ns:
                    src_errors.append(Msg("plan.source_changed"))
            except (OSError, UnsafePathError):
                src_errors.append(Msg("plan.source_missing"))
            for key in t.current_tags:
                try:
                    validate_key(key)
                except OverlayError:
                    src_errors.append(Msg("plan.tag_name_invalid", key=key))
            integ = effective_status(t)
            is_forced = t.id in forced_ids and integ == "corrupt"
            state.append(
                [t.id, t.rel_path, t.size, t.mtime_ns, t.current_tags, t.current_pictures,
                 src_errors, [integ == "corrupt", is_forced]]
            )
            for d in active:
                ext = exts[d]
                ctx = _track_context(
                    t, album, multidisc, provider, ext, cfgs[d].intl_titles, intl_format,
                )
                rendered = tpl.render_path(cfgs[d].template, ctx, cfg, reserve_last=len(ext) + 1)
                path, errors, warnings = _output_path(rendered, ext)
                depth = _album_folder_depth(rendered)
                suffix, suffix_error = suffix_by_dest.get(d, ("", None))
                if suffix and path and not errors:
                    album_name = ""
                    if not depth:
                        # Without an album segment in the profile, keep the full layout under the new folder.
                        album_name = tpl.sanitize_segment(
                            unicodedata.normalize("NFC", summary["name"] or summary["folder_name"]), cfg
                        ).lstrip(".")
                    path, depth, suffix_error = _apply_edition_suffix(path, depth, album_name, suffix, cfg)
                errors = [*src_errors, *errors, *original_conflicts(t.current_tags, cfgs[d].intl_titles)]
                if suffix_error:
                    errors.append(suffix_error)
                warnings = [*warnings, *_integrity_notes(integ, t.integrity_message, is_forced)]
                if integ == "corrupt" and not is_forced:
                    errors.append(Msg("plan.source_corrupt", detail=t.integrity_message or Msg("plan.integrity_failed_default")))
                item = PlanItem(
                    t.id, album.id, d, t.rel_path, path, errors, warnings,  # type: ignore[arg-type]
                    integrity=integ, forced=is_forced, lossy=t.lossy,
                    duration=t.duration, channels=t.channels, audition_encoded=audition.uses_encoder(t, d, cfgs),
                )
                if path and d in plan.bases:
                    if not errors:
                        try:
                            resolve_inside(plan.bases[d], path)
                        except UnsafePathError as exc:
                            item.errors.append(Msg("plan.unsafe_path", error=error_msg(exc)))
                    # the item carries the path as it really is on disk (existing casing, or the
                    # spelling another destination sharing this base path already planned)
                    real, there = caches[d].canonical(path)
                    caches[d].reserve(real)
                    item.path = real
                    seen.setdefault(_output_key(bases, d, real), []).append(item)
                    if (why := dir_problem(d, real)) is not None:
                        item.errors.append(why)
                    elif there:
                        if caches[d].is_dir(real):
                            item.errors.append(Msg("plan.dir_at_dest"))
                        else:
                            item.exists = True
                    if not item.errors and depth:
                        folder = plan.bases[d] / "/".join(real.split("/")[:depth])
                        if folder not in resolved_folders:
                            resolved_folders[folder] = folder.resolve()
                        resolved = resolved_folders[folder]
                        album_folders.setdefault(_norm_key(str(resolved)), (resolved, set()))[1].add(item.album_id)
                        if suffix:
                            edition_paths.setdefault(item.album_id, {}).setdefault(d, set()).add(str(folder))
                if cfgs[d].usb is not None and not item.errors:
                    try:
                        item.usb, issues = target_preview.embedded(t, d, cfgs[d])
                        issues.extend(portable.path_issues(item.path, cfgs[d].usb))
                        item.warnings.extend(issues)
                        target_preview.record(d, item.path, issues)
                    except portable.IMAGE_ERRORS:
                        item.errors.append(Msg("plan.usb_invalid"))
                plan.items.append(item)
        for d in active:
            sp = detect_split(
                album, plan.albums[album.id], d, cfgs[d].template, tracks,  # type: ignore[index]
                {i.track_id: i.path for i in plan.items[first_item:] if i.destination == d},
            )
            if sp is not None:
                plan.splits.append(sp)
        # cover.jpg per album folder (common parent of its track folders)
        for d in active:
            if not cfgs[d].cover_jpg:
                continue
            paths = [i.path for i in plan.items[first_item:] if i.destination == d and i.path]
            folders = [posixpath.dirname(p) for p in paths]
            common = posixpath.commonpath(folders) if folders else ""
            # An album split across folders (e.g. differing artist folders, already reported as a
            # split warning) has no common folder: write one cover.jpg in each of its folders.
            targets = [common] if common else _split_cover_folders(folders)
            for folder in targets or [""]:
                ci = CoverItem(album.id, d, posixpath.join(folder, "cover.jpg") if folder else "")  # type: ignore[arg-type]
                if not folder:
                    ci.errors.append(Msg("plan.cover_folder_unknown"))
                elif d in caches:
                    ci.path, there = caches[d].canonical(ci.path)
                    caches[d].reserve(ci.path)
                    if (why := dir_problem(d, ci.path)) is not None:
                        ci.errors.append(why)
                    elif there:
                        ci.exists = not caches[d].is_dir(ci.path)
                        if not ci.exists:
                            ci.errors.append(Msg("plan.cover_dir_exists"))
                if not ci.errors and (cfgs[d].usb or cfgs[d].folder_cover):
                    try:
                        ci.artwork = target_preview.folder(album, tracks, cfgs[d])
                        if ci.artwork is None:
                            target_preview.record(d, ci.path, [Msg("plan.folder_missing")])
                    except portable.IMAGE_ERRORS:
                        ci.errors.append(Msg("plan.usb_invalid"))
                plan.covers.append(ci)

        # extra files and manifest next to the FLAC album (DESIGN 13.7, 13.8)
        fcfg = cfgs["flac"]
        assert isinstance(fcfg, FlacConfig)
        if "flac" in active and (fcfg.extra_ext_set() or fcfg.manifest or album.liner_notes):
            fpaths = [i.path for i in plan.items[first_item:] if i.destination == "flac" and i.path]
            ffolders = [posixpath.dirname(p) for p in fpaths]
            fcommon = posixpath.commonpath(ffolders) if ffolders else ""
            ftargets = [fcommon] if fcommon else _split_cover_folders(ffolders)
            skip_files: list[Path] = []
            if fcfg.cover_jpg and album.cover_file:  # already the folder cover.jpg's fallback
                with contextlib.suppress(UnsafePathError, OSError):
                    skip_files.append(sources.resolve_source(settings, album.cover_file))
            found, warns = ex.collect(settings, album, tracks, fcfg.extra_ext_set(), skip_files)
            plan.warnings.extend(Msg("plan.album_prefix", album=plan.albums[album.id], warning=w) for w in warns)  # type: ignore[index]

            if notes := album.liner_notes:
                found.append(ex.SourceExtra("liner-notes.txt", None, "", len(notes["text"].encode()), 0, notes))
            for folder in ftargets or [""]:
                if not folder:
                    if found:
                        plan.extras.append(ExtraItem(
                            album.id, "flac", found[0].src_rel, found[0].src, found[0].size,  # type: ignore[arg-type]
                            found[0].mtime_ns, "",
                            [Msg("plan.extras_folder_unknown")],
                        ))
                    if fcfg.manifest:
                        plan.manifests.append(ManifestItem(
                            album.id, "flac", "", "",  # type: ignore[arg-type]
                            [Msg("plan.manifest_folder_unknown")],
                        ))
                    continue
                for x in found:
                    rel, err = ex.dest_name(x.sub, cfg)
                    it = ExtraItem(
                        album.id, "flac", x.src_rel, x.src, x.size, x.mtime_ns,  # type: ignore[arg-type]
                        posixpath.join(folder, rel) if rel else "", notes=x.notes,
                    )
                    if err:
                        it.errors.append(err)
                    elif "flac" in caches:
                        try:
                            resolve_inside(plan.bases["flac"], it.path)
                        except UnsafePathError as exc:
                            it.errors.append(Msg("plan.unsafe_path", error=error_msg(exc)))
                        it.path, it.exists = reserve("flac", it.path, it.errors)
                    plan.extras.append(it)
                if fcfg.manifest:
                    mi = ManifestItem(
                        album.id, "flac", folder, posixpath.join(folder, MANIFEST_NAME)  # type: ignore[arg-type]
                    )
                    if "flac" in caches:
                        mi.path, mi.exists = reserve("flac", mi.path, mi.errors)
                    plan.manifests.append(mi)

        # playlists: one <album>.m3u8 per album folder (group) of every destination that asks
        shared_first: dict[tuple[str, str], str] = {}  # (base, folder) -> first destination there
        for d in active:
            if not getattr(cfgs[d], "playlist", False) or d not in plan.bases:
                continue
            dpaths = [i.path for i in plan.items[first_item:] if i.destination == d and i.path]
            dfolders = [posixpath.dirname(p) for p in dpaths]
            dcommon = posixpath.commonpath(dfolders) if dfolders else ""
            dtargets = [dcommon] if dcommon else _split_cover_folders(dfolders)
            aname = summary["name"] or summary["folder_name"] or "playlist"
            for folder in dtargets or [""]:
                if not folder:
                    plan.playlists.append(PlaylistItem(
                        album.id, d, "", "",  # type: ignore[arg-type]
                        [Msg("plan.playlist_folder_unknown")],
                    ))
                    continue
                key = (str(plan.bases[d]), folder)
                # two destinations writing into the same folder: the first keeps the plain name,
                # the others get their label (the playlists list different files)
                first = shared_first.setdefault(key, d)
                fname = f"{aname}.{PLAYLIST_EXT}" if first == d else f"{aname} ({plan.labels[d]}).{PLAYLIST_EXT}"
                rel, err = ex.dest_name(fname, cfg)
                pi = PlaylistItem(
                    album.id, d, folder, posixpath.join(folder, rel) if rel else "",  # type: ignore[arg-type]
                )
                if err:
                    pi.errors.append(err)
                else:
                    try:
                        resolve_inside(plan.bases[d], pi.path)
                    except UnsafePathError as exc:
                        pi.errors.append(Msg("plan.unsafe_path", error=error_msg(exc)))
                    pi.path, pi.exists = reserve(d, pi.path, pi.errors)
                plan.playlists.append(pi)

        # lyrics: <track stem>.lrc beside every written track that has synced lyrics (DESIGN 18.1)
        synced = {t.id: lrc_text(t.current_tags) for t in tracks}
        for d in active:
            if not getattr(cfgs[d], "lrc", False) or d not in plan.bases:
                continue
            for it in plan.items[first_item:]:
                if it.destination != d or not it.path or not synced.get(it.track_id):
                    continue
                stem = posixpath.splitext(posixpath.basename(it.path))[0]
                rel, err = ex.dest_name(f"{stem}.{LRC_EXT}", cfg)
                li = LrcItem(
                    it.track_id, album.id, d,  # type: ignore[arg-type]
                    posixpath.join(posixpath.dirname(it.path), rel) if rel else "",
                )
                if err:
                    li.errors.append(err)
                else:
                    try:
                        resolve_inside(plan.bases[d], li.path)
                    except UnsafePathError as exc:
                        li.errors.append(Msg("plan.unsafe_path", error=error_msg(exc)))
                    li.path, li.exists = reserve(d, li.path, li.errors)
                plan.lrcs.append(li)

        # checksum files: .ffp / .md5 per album folder of the FLAC destinations that ask (DESIGN 17.9)
        ck_first: dict[tuple[str, str, str], str] = {}
        for d in active:
            kinds = cks.wanted(getattr(cfgs[d], "checksums", "none"))
            if not kinds or d not in plan.bases:
                continue
            dpaths = [i.path for i in plan.items[first_item:] if i.destination == d and i.path]
            dfolders = [posixpath.dirname(p) for p in dpaths]
            dcommon = posixpath.commonpath(dfolders) if dfolders else ""
            dtargets = [dcommon] if dcommon else _split_cover_folders(dfolders)
            for folder in dtargets or [""]:
                for kind in kinds:
                    if not folder:
                        plan.checksums.append(ChecksumItem(
                            album.id, d, "", "", kind,  # type: ignore[arg-type]
                            [Msg("plan.checksum_folder_unknown")],
                        ))
                        continue
                    key = (str(plan.bases[d]), folder, kind)
                    first = ck_first.setdefault(key, d)  # two destinations in one folder: label the 2nd
                    stem = posixpath.basename(folder)
                    fname = f"{stem}.{kind}" if first == d else f"{stem} ({plan.labels[d]}).{kind}"
                    rel, err = ex.dest_name(fname, cfg)
                    ci = ChecksumItem(album.id, d, folder, posixpath.join(folder, rel) if rel else "", kind)  # type: ignore[arg-type]
                    if err:
                        ci.errors.append(err)
                    else:
                        try:
                            resolve_inside(plan.bases[d], ci.path)
                        except UnsafePathError as exc:
                            ci.errors.append(Msg("plan.unsafe_path", error=error_msg(exc)))
                        ci.path, ci.exists = reserve(d, ci.path, ci.errors)
                    plan.checksums.append(ci)

    plan.edition_folders = {
        album_id: {d: sorted(paths) for d, paths in folders.items()}
        for album_id, folders in edition_paths.items()
    }
    folder_warnings = _check_folders(session, plan, albums, all_tracks, album_folders)
    _check_collisions(plan, cfgs, seen)
    _encoding_warnings(plan, cfgs, all_tracks)
    _integrity_messages(plan, cfgs, all_tracks)
    plan.notes.extend(plan_notes_lossy)
    _portable_warnings(plan, cfgs, target_preview)
    plan.recovery_signature = _recovery_signature(plan, profile, enc, cfg, intl_format, cfgs, state)
    _bind_approval(session, plan, folder_warnings)
    if include_space:
        from .space import estimate
        plan.space = estimate(plan, all_tracks, cfgs, enc)
    return plan
