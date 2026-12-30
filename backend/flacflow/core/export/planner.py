"""Export planner (DESIGN 6.2): output paths, blocking errors, existing files, plan token."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ...db.models import Album, EncoderProfile, ExportProfile, Track, Workspace
from ...i18n import LocalizedError, Msg, error_msg
from ...settings import Settings
from .. import history, mastering, preview_results, publication, sources, tiers
from .. import lossy as L
from .. import tags as T
from .. import template as tpl
from ..editions import split_title
from ..integrity import effective_status
from ..intl_compose import DEFAULT_FORMAT, IntlMode, original_conflicts, primary_tags
from ..overlay import OverlayError, validate_key
from ..paths import UnsafePathError, resolve_inside, split_staged_rel
from ..providers import load_book
from ..scan import SOURCE_EXTS
from ..summary import album_summary, source_kind, source_summary
from . import audition, flac_lite
from . import destinations as dst
from . import lossy_encoder as lossy
from . import targets as portable
from .plan_files import (
    AlbumFiles,
    ChecksumItem,
    CoverItem,
    ExtraItem,
    LrcItem,
    ManifestItem,
    PlaylistItem,
)
from .profiles import (
    DESTINATIONS,
    DestinationConfig,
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
    disc_number: str = ""
    track_number: str = ""

    def view(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "disc_number": self.disc_number,
            "track_number": self.track_number,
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
            preview_results.watch(p)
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
        errors.append(Msg("plan.empty_after_sanitize", var=v, value=res.vanished.get(v, "")))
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


def _has_label(folder: str, label: str) -> bool:
    # Only complete tokens count. Music does not include US and CAT-10 does not include CAT-1.
    return bool(re.search(r"(?<![\w-])" + re.escape(label) + r"(?![\w-])", folder, re.I))


def _source_labels(tracks: list[Track], provider: str, dest: DestinationConfig,
                   cfg: tpl.SanitizeConfig) -> tuple[list[str], Msg | None]:
    editions = set()
    for track in tracks:
        title = T.get_first(track.current_tags, "ALBUM") or ""
        labels = [v.strip() for v in T.get_values(track.current_tags, "EDITION") if v.strip()]
        editions.update(labels or [split_title(title)[1]])
    if len(editions) != 1:
        return [], Msg("plan.edition_inconsistent")
    edition = editions.pop()
    if dest.edition_omit_standard and edition.strip().casefold() in {"standard", "standard edition"}:
        edition = ""
    values = [edition]
    rows = [t.current_tags for t in tracks]
    if dest.edition_mastering:
        master = mastering.common(rows)
        if master is None:
            return [], Msg("plan.edition_inconsistent")
        if master and not _has_label(edition, master):
            values.append(master)
    for enabled, tag in ((dest.edition_catalog, "CATALOGNUMBER"), (dest.edition_country, "RELEASECOUNTRY")):
        if enabled:
            item = publication.evidence(rows, tag)
            if item["sources"] and not item["value"]:
                return [], Msg("plan.edition_inconsistent")
            if item["value"]:
                values.append(item["value"])
    resolutions = {(0 if t.lossy else t.bit_depth, t.sample_rate) for t in tracks}
    if len(resolutions) > 1:
        values.append("Mixed")
    else:
        bits, rate = resolutions.pop()
        hz = f"{rate} Hz" if dest.edition_folders == "raw" else f"{rate / 1000:g}kHz"
        if bits and rate:
            values.append(f"{bits} bit {hz}" if dest.edition_folders == "raw" else f"{bits}bit-{hz}")
        elif rate:
            values.append(hz)
    if dest.edition_provider:
        values.append(provider)
    labels = [tpl.sanitize_segment(value, cfg) for value in values if value]
    if any(not label or "/" in label or chr(92) in label for label in labels):
        return [], Msg("plan.edition_segment")
    return labels, None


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
    session: Session, tracks: list[Track], plan: ExportPlan,
) -> list[Msg]:
    """Group confirmed path changes by album and destination, counting each planned file once."""
    items, bases = plan.items, plan.bases
    translated = {t.rel_path: t.size for t in tracks if t.album_id in plan.edition_folders or any(T.is_intl_key(k) for k in t.current_tags)}
    planned = {(i.src_rel, i.destination): i for i in items
               if i.src_rel in translated and i.path and not i.exists and not i.errors and i.destination in bases}
    sources = sorted({src for src, _ in planned})
    groups: dict[tuple[int, str], list[dict[str, str]]] = {}
    for old in history.previous_exports(session, sources):
        item = planned.get((old.src_rel, old.destination))
        if not item or old.src_size != translated[old.src_rel]:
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
            groups.setdefault((item.album_id, item.destination), []).append(
                {"old": old.dest_path, "new": str(base / item.path)}
            )
            del planned[old.src_rel, old.destination]
    warnings = []
    for (_, destination), files in groups.items():
        files.sort(key=lambda pair: pair["new"])
        warnings.append(Msg(
            "plan.previous_intl_path", destination=plan.labels[destination], n=len(files),
            old=os.path.commonpath([str(Path(pair["old"]).parent) for pair in files]),
            new=os.path.commonpath([str(Path(pair["new"]).parent) for pair in files]),
            files=files,
        ))
    return warnings


class _OutputPaths:
    """Reserve names across all albums and destinations without creating anything on disk."""

    def __init__(self, bases: dict[str, Path], guard: dst.Guard) -> None:
        self.bases = bases
        self.guard = guard
        by_base = {base: _DirCache(base) for base in set(bases.values())}
        self.caches = {d: by_base[base] for d, base in bases.items()}
        self.dir_checked: dict[str, Msg | None] = {}
        self.seen: dict[str, list[PlanItem]] = {}
        self.album_folders: dict[str, tuple[Path, set[int]]] = {}
        self.resolved_folders: dict[Path, Path] = {}
        self.edition_paths: dict[int, dict[str, set[str]]] = {}

    def reserve(
        self, item: PlanItem | CoverItem | ExtraItem | ManifestItem | PlaylistItem | ChecksumItem | LrcItem,
    ) -> None:
        d = item.destination
        cache = self.caches[d]
        item.path, exists = cache.canonical(item.path)
        cache.reserve(item.path)
        folder = posixpath.join(str(self.bases[d]), posixpath.dirname(item.path))
        if folder not in self.dir_checked:
            self.dir_checked[folder] = self.guard.dir_problem(Path(folder))
        if (why := self.dir_checked[folder]) is not None:
            item.errors.append(why)
        elif exists and cache.is_dir(item.path):
            item.errors.append(Msg("plan.cover_dir_exists") if isinstance(item, CoverItem) else Msg("plan.dir_at_dest"))
        else:
            item.exists = exists

    def track(self, item: PlanItem, depth: int, suffix: str) -> None:
        d = item.destination
        if not item.path or d not in self.bases:
            return
        if not item.errors:
            try:
                resolve_inside(self.bases[d], item.path)
            except UnsafePathError as exc:
                item.errors.append(Msg("plan.unsafe_path", error=error_msg(exc)))
        self.reserve(item)
        self.seen.setdefault(_output_key(self.bases, d, item.path), []).append(item)
        if not item.errors and depth:
            folder = self.bases[d] / "/".join(item.path.split("/")[:depth])
            if folder not in self.resolved_folders:
                self.resolved_folders[folder] = folder.resolve()
            resolved = self.resolved_folders[folder]
            self.album_folders.setdefault(_norm_key(str(resolved)), (resolved, set()))[1].add(item.album_id)
            if suffix:
                self.edition_paths.setdefault(item.album_id, {}).setdefault(d, set()).add(str(folder))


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
    album_folders: dict[str, tuple[Path, set[int]]], recovering: bool,
) -> list[Msg]:
    # An album folder can collide even when all track filenames differ.
    album_sources = {a.id: a.folder_rel for a in albums}
    existing_tracks = {
        _norm_key(str((plan.bases[i.destination] / i.path).resolve()))
        for i in plan.items if i.exists
    }
    separate = {a.id for a in albums if (a.purchase_choice or {}).get("action") == "both"}
    folder_warnings = []
    for folder, ids in album_folders.values():
        if len(ids) > 1:
            plan.errors.append(Msg(
                "plan.shared_album_folder",
                path=folder,
                albums=", ".join(f"{plan.albums[i]} ({album_sources[i]})" for i in sorted(ids)),
            ))
        elif ids & separate and _unplanned_audio(folder, existing_tracks if recovering else set()) is not None:
            plan.errors.append(Msg("plan.edition_occupied", path=folder))
        elif (example := _unplanned_audio(folder, existing_tracks)) is not None:
            folder_warnings.append(Msg("plan.unplanned_folder_audio", path=folder, file=example))
    folder_warnings.extend(_previous_paths(session, all_tracks, plan))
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
    for output in outputs:
        if output.exists and output.path and output.destination in plan.bases and not output.errors:
            preview_results.watch(plan.bases[output.destination] / output.path)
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


def _destination_bases(
    settings: Settings, guard: dst.Guard, destinations: list[str], cfgs: dict[str, DestinationConfig],
    labels: dict[str, str], plan_errors: list[str],
) -> dict[str, Path]:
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
    return bases


def _check_encoders(
    session: Session, destinations: list[str], cfgs: dict[str, DestinationConfig], plan_errors: list[str],
) -> EncoderProfile | None:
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
    return enc


def _active_destinations(
    plan: ExportPlan, cfgs: dict[str, DestinationConfig], album_id: int, tracks: list[Track], notes: list[Msg],
) -> list[str]:
    """A mixed album follows the strictest source codec to prevent lossy re-encoding."""
    lossy_tracks = [t for t in tracks if t.lossy]
    if not lossy_tracks:
        return plan.destinations
    summary = source_summary(tracks)
    description = summary if isinstance(summary, str) else ""
    active, skipped = [], []
    for d in plan.destinations:
        codec = cfgs[d].codec if isinstance(cfgs[d], OpusConfig) else None
        if all(L.destination_ok(t.codec, d, codec) for t in lossy_tracks):
            active.append(d)
            notes.append(Msg("plan.lossy_copied", album=plan.albums[album_id], label=plan.labels[d], format=description))
        else:
            skipped.append(d)
            notes.append(Msg("plan.lossy_no_reencode", album=plan.albums[album_id], label=plan.labels[d]))
    plan.lossy_albums[album_id] = {
        "kind": source_kind(tracks), "summary": description, "exported": active, "skipped": skipped,
    }
    return active


def _source_errors(settings: Settings, t: Track, problem: Msg | None) -> list[str]:
    src_errors: list[str] = [problem] if problem else []
    try:
        path = sources.resolve_source(settings, t.rel_path)
        preview_results.watch(path)
        st = path.stat()
        if st.st_size != t.size or st.st_mtime_ns != t.mtime_ns:
            src_errors.append(Msg("plan.source_changed"))
    except (OSError, UnsafePathError):
        src_errors.append(Msg("plan.source_missing"))
    for key in t.current_tags:
        try:
            validate_key(key)
        except OverlayError:
            src_errors.append(Msg("plan.tag_name_invalid", key=key))
    return src_errors


@dataclass
class _PlanBuilder:
    plan: ExportPlan
    settings: Settings
    paths: _OutputPaths
    cfgs: dict[str, DestinationConfig]
    cfg: tpl.SanitizeConfig
    exts: dict[str, str]
    intl_format: str
    target_preview: portable.TargetPreview
    forced_ids: set[int]
    mount_problems: dict[str, Msg] | None
    zip_error: Msg | None
    lossy_notes: list[Msg] = field(default_factory=list)
    state: list[Any] = field(default_factory=list)

    def add_album(self, album: Album, tracks: list[Track], provider: str) -> None:
        plan, cfgs = self.plan, self.cfgs
        assert album.id is not None
        summary = album_summary(album, tracks)
        plan.albums[album.id] = (
            f"{summary['artist'] or '?'} — {summary['name'] or summary['folder_name']}"
        )
        active = _active_destinations(plan, cfgs, album.id, tracks, self.lossy_notes)
        missing_cover = sum(not t.current_pictures for t in tracks)
        if active and 0 < missing_cover < len(tracks):
            plan.warnings.append(Msg("plan.partial_cover", album=summary["name"], n=missing_cover * len(active)))
        name = summary["name"] or summary["folder_name"]
        if album.cover_file and missing_cover == len(tracks) and any(not cfgs[d].cover_jpg for d in active):
            plan.warnings.append(Msg("plan.folder_cover", album=name, album_id=album.id))
        items = self._tracks(album, tracks, active, provider, name)
        plan.items.extend(items)
        for d in active:
            sp = detect_split(
                album, plan.albums[album.id], d, cfgs[d].template, tracks,
                {i.track_id: i.path for i in items if i.destination == d},
            )
            if sp is not None:
                plan.splits.append(sp)

        files = AlbumFiles(plan, self.paths, cfgs, self.cfg, album, tracks, active, items)
        files.covers(self.target_preview)
        files.extras(self.settings)
        files.playlists(name or "playlist")
        files.lyrics()
        files.checksums()

    def _tracks(
        self, album: Album, tracks: list[Track], active: list[str], provider: str, name: str,
    ) -> list[PlanItem]:
        items: list[PlanItem] = []
        cfgs, cfg, exts, intl_format = self.cfgs, self.cfg, self.exts, self.intl_format
        multidisc = tpl.album_is_multidisc([(t.current_tags, t.suggested_disc) for t in tracks])
        suffix_template = self.plan.album_folder_suffixes.get(album.id)
        suffix_by_dest: dict[str, tuple[str, Msg | None]] = {}
        automatic = {}
        for d in active:
            if not suffix_template and cfgs[d].edition_folders != "off":
                automatic[d] = _source_labels(tracks, provider, cfgs[d], cfg)
            if suffix_template:
                contexts = [
                    _track_context(t, album, multidisc, provider, exts[d], cfgs[d].intl_titles, intl_format)
                    for t in tracks
                ]
                suffix_by_dest[d] = _edition_suffix(suffix_template, contexts, cfg)
        for t in tracks:
            # the source must be unchanged since it was loaded
            archive = split_staged_rel(t.rel_path)
            problem = self.mount_problems.get(archive[0]) if archive and self.mount_problems is not None else self.zip_error
            src_errors = _source_errors(self.settings, t, problem)
            integ = effective_status(t)
            is_forced = t.id in self.forced_ids and integ == "corrupt"
            self.state.append(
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
                if d in automatic:
                    labels, suffix_error = automatic[d]
                    folder_name = path.split("/")[depth - 1] if path and depth else name
                    suffix = " ".join(f"[{label}]" for label in dict.fromkeys(labels) if not _has_label(folder_name, label))
                if suffix and path and not errors:
                    album_name = ""
                    if not depth:
                        # Without an album segment in the profile, keep the full layout under the new folder.
                        album_name = tpl.sanitize_segment(
                            unicodedata.normalize("NFC", name), cfg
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
                    disc_number=T.get_first(t.current_tags, "DISCNUMBER") or str(t.suggested_disc or ""),
                    track_number=T.get_first(t.current_tags, "TRACKNUMBER") or "",
                    duration=t.duration, channels=t.channels, audition_encoded=audition.uses_encoder(t, d, cfgs),
                )
                self.paths.track(item, depth, suffix)
                if cfgs[d].usb is not None and not item.errors:
                    try:
                        item.usb, issues = self.target_preview.embedded(t, d, cfgs[d])
                        issues.extend(portable.path_issues(item.path, cfgs[d].usb))
                        item.warnings.extend(issues)
                        self.target_preview.record(d, item.path, issues)
                    except portable.IMAGE_ERRORS:
                        item.errors.append(Msg("plan.usb_invalid"))
                items.append(item)
        return items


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
    recovering: bool = False,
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
    ws_dir = sources.guard_dir(settings, ws) or settings.source
    guard = dst.Guard(settings, ws_dir)
    bases = _destination_bases(settings, guard, destinations, cfgs, labels, plan_errors)
    enc = _check_encoders(session, destinations, cfgs, plan_errors)

    albums, by_album = _selected_albums(session, ws, album_ids, projected_tracks)
    all_tracks = [t for a in albums for t in by_album[a.id]]  # type: ignore[index]
    suffixes = {
        a.id: suffix for a in albums
        if (suffix := (album_folder_suffixes or {}).get(a.id, "").strip())
    }

    for album in albums:
        choice = album.purchase_choice or {}
        if choice.get("library_id") and choice.get("action") in ("skip", "both"):
            from ..purchase_compare import valid_choice

            if not valid_choice(session, settings, album):
                plan_errors.append(Msg("purchase.stale"))
                continue
        if choice.get("action") == "both":
            suffixes.setdefault(album.id, choice["suffix"].strip())

    book = load_book(session)
    plan = ExportPlan(
        profile_id=profile.id, profile_name=profile.name, destinations=destinations,
        album_ids=[a.id for a in albums], items=[], covers=[], errors=plan_errors,
        warnings=[], token="", labels=labels, bases=bases, album_folder_suffixes=suffixes,
    )
    paths = _OutputPaths(bases, guard)
    problems = sources.mount_problems(settings, ws)
    builder = _PlanBuilder(
        plan=plan, settings=settings, paths=paths, cfgs=cfgs, cfg=cfg, exts=exts,
        intl_format=intl_format, target_preview=target_preview,
        forced_ids=set(force_tracks or []), mount_problems=problems if ws.mounts else None,
        zip_error=sources.zip_problem(settings, ws),
    )
    for index, album in enumerate(albums):
        preview_results.advance(index, len(albums))
        tracks = by_album[album.id]  # type: ignore[index]
        provider_id = (projected_providers or {}).get(album.id, album.provider_id)
        prov = book.providers.get(provider_id) if provider_id is not None else None
        builder.add_album(album, tracks, prov.name if prov else "")

    preview_results.advance(len(albums), len(albums))
    plan.edition_folders = {
        album_id: {d: sorted(paths) for d, paths in folders.items()}
        for album_id, folders in paths.edition_paths.items()
    }
    folder_warnings = _check_folders(session, plan, albums, all_tracks, paths.album_folders, recovering)
    _check_collisions(plan, cfgs, paths.seen)
    _encoding_warnings(plan, cfgs, all_tracks)
    _integrity_messages(plan, cfgs, all_tracks)
    plan.notes.extend(builder.lossy_notes)
    _portable_warnings(plan, cfgs, target_preview)
    plan.recovery_signature = _recovery_signature(plan, profile, enc, cfg, intl_format, cfgs, builder.state)
    _bind_approval(session, plan, folder_warnings)
    if include_space:
        from .space import estimate
        plan.space = estimate(plan, all_tracks, cfgs, enc)
    return plan
