"""Applica struttura (DESIGN 14.7): move the audio files of a folder under the export roots to the
paths a template gives them, with their related files.

The tool is stateless like the rest of the app (DESIGN 14): it never reads the export history. It
scans the chosen folder, reads the tags of every audio file (FLAC, MP3, Opus, M4A) and renders the
template with the same engine and sanitization as the export. The *plan* (preview) lists

* what moves (grouped by album), old -> new, keeping the extension of each file;
* what is left out: files already in place, files whose template variables are missing, conflicts
  (with an existing file that does not move, or between two moved files, case-insensitively) and
  unreadable files.

Related files follow an album when its old folder maps to exactly one new folder: images
(``.jpg``/``.png``), extras (``.pdf .cue .log .txt``), ``flacflow.json``, ``.m3u8`` playlists and
``.ffp`` / ``.md5`` checksum files (rewritten with the new relative paths). The run is a background job: rename on the same
filesystem, copy -> verify (size and sha256) -> delete across filesystems. A file is never
overwritten, symlinks are skipped, every write goes through the Guard, and the folders left empty
are removed up to (excluding) the chosen folder.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import posixpath
import re
import threading
import time
import unicodedata
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import mutagen
from sqlalchemy import Engine

from ..i18n import LocalizedError, LocalizedOSError, Msg, error_msg, os_msg
from ..settings import Settings
from . import activity, history
from . import structure_tags as st
from . import tags as T
from . import template as tpl
from .compare.tagscmp import read_tags
from .events import EventBus
from .export import destinations as dst
from .export import planner
from .export.id3 import MB_TXXX
from .export.id3 import SIMPLE_FRAMES as ID3_SIMPLE
from .export.profiles import MANIFEST_NAME
from .intl_compose import IntlMode, OriginalTagConflict, source_names
from .scan import disc_number

AUDIO_EXTS = {".flac": "flac", ".mp3": "mp3", ".opus": "opus", ".m4a": "aac"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
EXTRA_EXTS = {".pdf", ".cue", ".log", ".txt"}
PLAYLIST_EXT = ".m3u8"
CHECKSUM_EXTS = {".ffp": "ffp", ".md5": "md5"}  # DESIGN 17.9
MAX_FILES = 100_000  # files of the chosen folder (everything counts: conflicts need the whole tree)
MAX_LISTED = 2000  # entries of each excluded list shown in the preview (the totals count them all)
MAX_REPORT_FILES = 20_000
CHUNK = 1 << 20

# ID3 frame -> normalized (Vorbis style) tag name, as the rest of the app calls them
# the inverse of the export mapping (export/id3.py), so a template reads what FlacFlow wrote
ID3_TO_TAG = {
    **{frame.__name__: key for key, frame in ID3_SIMPLE.items()},
    "TDRC": "DATE", "TRCK": "TRACKNUMBER", "TPOS": "DISCNUMBER", "TPUB": "LABEL", "TDOR": "ORIGINALDATE",
}
TXXX_TO_TAG = {desc.upper(): key for key, desc in MB_TXXX.items()}


class RestructureError(LocalizedError):
    """A request the tool refuses (bad folder, bad template...)."""


class RestructureBusy(LocalizedError):
    pass


class StalePlan(LocalizedError):
    pass


def norm_key(path: str) -> str:
    """Collision key: case-insensitive and NFC (SMB shares, macOS)."""
    return unicodedata.normalize("NFC", path).casefold()


# ------------------------------------------------------------------ folder and Guard


def restructure_guard(settings: Settings, ws_dir: Path | None) -> dst.Guard:
    """The export Guard plus the staging folder: source, config, workspace, archive and reference
    roots are never written."""
    return dst.Guard(
        settings, ws_dir,
        extra=[("staging", settings.staging_dir)],
    )


def safe_folder(settings: Settings, guard: dst.Guard, raw: str) -> Path:
    """Resolved path of an existing folder inside an *export* root and clear of everything the
    Guard protects. Reference roots (read-only, DESIGN 14.13) are refused with their own message."""
    if not dst.is_absolute_path(raw) or ".." in Path(raw).parts:
        raise RestructureError(Msg("path.invalid"))
    p = Path(os.path.normpath(raw)).resolve()
    if any(dst.inside(r.resolve(), p) for r in dst.forbidden_reference_roots(settings)):
        raise RestructureError(Msg("restructure.in_reference"))
    if not any(dst.inside(r.resolve(), p) for r in settings.allowed_roots):
        raise RestructureError(Msg("restructure.outside_roots"))
    if not p.is_dir():
        raise RestructureError(Msg("browse.folder_not_found"))
    if (why := guard.dir_problem(p)) is not None:
        raise RestructureError(why)
    # a folder that CONTAINS a protected one (source, archive, staging...) would let the move
    # take originals out of it: refused by path and by identity
    if (why := guard.static_problem(p)) is not None:
        raise RestructureError(Msg("restructure.folder_problem", why=why))
    return p


# ------------------------------------------------------------------ scan


@dataclass
class Inventory:
    root: Path
    files: dict[str, tuple[int, int]] = field(default_factory=dict)  # rel -> (size, mtime_ns)
    dirs: set[str] = field(default_factory=set)  # rels of the (non hidden) folders, root excluded
    symlinks: list[str] = field(default_factory=list)
    truncated: bool = False
    blocked: list[str] = field(default_factory=list)  # protected folders below the root: not scanned


def scan_tree(
    root: Path, cancel: threading.Event | None = None, on_progress: Callable[[int], None] | None = None,
    guard: dst.Guard | None = None,
) -> Inventory:
    """Every regular file and folder below ``root`` (links are listed apart and never followed;
    hidden folders are ignored, hidden files count only as names that may be in the way). With a
    ``guard`` every folder it protects (by path or identity) is skipped with everything below it."""
    inv = Inventory(root)
    stack = [""]
    while stack:
        if cancel is not None and cancel.is_set():
            raise Cancelled
        rel_dir = stack.pop()
        try:
            entries = sorted(os.scandir(root / rel_dir if rel_dir else root), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            rel = f"{rel_dir}/{e.name}" if rel_dir else e.name
            try:
                if e.is_symlink() or os.path.isjunction(e.path):
                    inv.symlinks.append(rel)
                elif e.is_dir(follow_symlinks=False):
                    if guard is not None and guard.dir_problem(Path(e.path)) is not None:
                        inv.blocked.append(rel)
                    elif not e.name.startswith("."):
                        inv.dirs.add(rel)
                        stack.append(rel)
                elif e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    inv.files[rel] = (st.st_size, st.st_mtime_ns)
            except OSError:
                continue
        if on_progress is not None:
            on_progress(len(inv.files))
        if len(inv.files) > MAX_FILES:
            inv.truncated = True
            break
    return inv


# ------------------------------------------------------------------ tags


def _id3_to_tags(frames: dict[str, Any]) -> T.Tags:
    out: T.Tags = {}
    for key, entry in frames.items():
        fid = key.split(":", 1)[0]
        vals = [str(v) for v in entry["values"] if str(v).strip()]
        if fid == "TXXX":
            name = key[5:].strip().upper()
            name = TXXX_TO_TAG.get(name, name)
        elif fid == "COMM":
            name = "COMMENT" if key.split(":")[1:2] == [""] else ""
        elif fid == "GRP1":
            name = "GROUPING"
        elif fid == "TIT1" and "GRP1" in frames:
            name = "WORK"
        elif fid == "TYER":
            name = "" if "TDRC" in frames else "DATE"
        else:
            name = ID3_TO_TAG.get(fid, "")
        if name and vals:
            out.setdefault(name, []).extend(vals)
    return out


def read_audio_tags(path: Path, kind: str) -> T.Tags:
    """Normalized tags of one file: Vorbis comments (FLAC, Opus), ID3 frames mapped to the Vorbis
    names (MP3), MP4 atoms through ``atoms_to_tags`` (M4A). Same readers as the comparison."""
    frames = read_tags(path, kind)["frames"]
    if kind == "mp3":
        return _id3_to_tags(frames)
    return {k: [str(v) for v in e["values"]] for k, e in frames.items()}


@dataclass
class AudioFile:
    rel: str
    kind: str
    ext: str  # as on disk, without the dot
    size: int
    mtime_ns: int
    tags: T.Tags = field(default_factory=dict)
    samplerate: int | None = None
    bitdepth: int | None = None
    error: str | None = None
    skip: bool = False  # an audio file this scan does not handle (another format): it only counts as present


def _read_one(root: Path, rel: str, size: int, mtime_ns: int, handled: bool = True) -> AudioFile:
    ext = os.path.splitext(rel)[1]
    a = AudioFile(rel, AUDIO_EXTS[ext.lower()], ext.lstrip("."), size, mtime_ns, skip=not handled)
    if not handled:
        return a
    path = root / rel
    try:
        a.tags = read_audio_tags(path, a.kind)
    except Exception as exc:  # noqa: BLE001 - one odd file must not stop the scan
        a.error = Msg("restructure.tags_unreadable", type=type(exc).__name__)
        return a
    with contextlib.suppress(Exception):
        info = mutagen.File(path).info  # type: ignore[union-attr]
        a.samplerate = int(getattr(info, "sample_rate", 0) or 0) or None
        a.bitdepth = int(getattr(info, "bits_per_sample", 0) or 0) or None
    return a


# ------------------------------------------------------------------ plan


def _album_key(a: AudioFile) -> str:
    artist = T.get_first(a.tags, "ALBUMARTIST") or T.get_first(a.tags, "ARTIST") or ""
    album = T.get_first(a.tags, "ALBUM") or ""
    if not album.strip():  # no album tag: the folder is the album
        return "dir\x00" + posixpath.dirname(a.rel)
    return f"{norm_key(artist.strip())}\x00{norm_key(album.strip())}"


def _album_label(a: AudioFile) -> str:
    artist = T.get_first(a.tags, "ALBUMARTIST") or T.get_first(a.tags, "ARTIST") or ""
    album = T.get_first(a.tags, "ALBUM") or ""
    if not album.strip():
        return posixpath.dirname(a.rel) or Msg("restructure.chosen_folder")
    return f"{artist.strip()} — {album.strip()}" if artist.strip() else album.strip()


@dataclass
class RelatedMove:
    src: str  # rel to the chosen folder
    dst: str
    kind: str  # image | extra | manifest | playlist | checksum
    album: str  # album key
    skip: str | None = None  # why it will not move (a conflict)

    def view(self) -> dict[str, Any]:
        return {"from": self.src, "to": self.dst, "kind": self.kind, "skip": self.skip}


@dataclass
class Plan:
    root: Path
    template: str
    token: str
    inv: Inventory
    audio: dict[str, AudioFile]
    new_path: dict[str, str]  # movable rel -> new rel
    album_of: dict[str, str]
    labels: dict[str, str]  # album key -> label
    in_place: list[str]
    missing: dict[str, list[str]]
    conflicts: dict[str, tuple[str, str]]  # rel -> (new rel, reason)
    unreadable: dict[str, str]
    case_warnings: list[str]
    truncated: bool = False
    scope: str = ""  # profile mode: where the scanned folder sits inside ``root`` (the destination base); "" = it is the root

    @property
    def movable(self) -> list[str]:
        return sorted(self.new_path)

    def view(self) -> dict[str, Any]:
        related, _ = compute_related(self, set(self.new_path))
        by_album: dict[str, list[str]] = defaultdict(list)
        for rel in self.movable:
            by_album[self.album_of[rel]].append(rel)
        rel_by_album: dict[str, list[RelatedMove]] = defaultdict(list)
        for r in related:
            rel_by_album[r.album].append(r)
        albums = []
        for key in sorted(by_album, key=lambda k: self.labels[k].casefold()):
            files = by_album[key]
            albums.append({
                "key": key,
                "label": self.labels[key],
                "files": [{"id": r, "from": r, "to": self.new_path[r]} for r in files],
                "related": [r.view() for r in rel_by_album.get(key, [])],
            })
        return {
            "token": self.token,
            "root": str(self.root),
            "template": self.template,
            "albums": albums,
            "in_place": self.in_place[:MAX_LISTED],
            "missing": [{"path": p, "reasons": r} for p, r in sorted(self.missing.items())][:MAX_LISTED],
            "conflicts": [
                {"path": p, "to": n, "reason": why} for p, (n, why) in sorted(self.conflicts.items())
            ][:MAX_LISTED],
            "unreadable": [{"path": p, "error": e} for p, e in sorted(self.unreadable.items())][:MAX_LISTED],
            "warnings": self.case_warnings,
            "totals": {
                "audio": len(self.audio),
                "movable": len(self.new_path),
                "albums": len(albums),
                "in_place": len(self.in_place),
                "missing": len(self.missing),
                "conflicts": len(self.conflicts),
                "unreadable": len(self.unreadable),
                "related": sum(1 for r in related if r.skip is None),
                "related_skipped": sum(1 for r in related if r.skip is not None),
                "symlinks_skipped": len(self.inv.symlinks),
            },
        }


def _token(root: Path, template: str, replacements: dict[str, str], inv: Inventory) -> str:
    h = hashlib.sha256()
    h.update(json.dumps([str(root), template, replacements], sort_keys=True).encode())
    _inv_digest(h, inv)
    return h.hexdigest()


def _inv_digest(h: Any, inv: Inventory) -> None:
    for rel in sorted(inv.files):
        h.update(f"\x00{rel}\x00{inv.files[rel][0]}\x00{inv.files[rel][1]}".encode())
    for d in sorted(inv.dirs):
        h.update(f"\x01{d}".encode())
    for s in sorted(inv.symlinks):
        h.update(f"\x02{s}".encode())


@dataclass
class PlanCtx:
    """What a derived file (MP3, Opus...) takes from the FLAC it was made from: the template of its
    destination is rendered with the tags of the FLAC (never with the file's own, possibly stale, ones)."""

    tags: T.Tags
    multidisc: bool
    suggested_disc: int | None
    samplerate: int | None
    bitdepth: int | None
    album_key: str
    album_label: str
    orig_tags: T.Tags | None = None


def scan_audio(
    root: Path, workers: int = 4, cancel: threading.Event | None = None,
    on_progress: Callable[[int, int], None] | None = None, guard: dst.Guard | None = None,
    exts: frozenset[str] | None = None, progress_base: int = 0, progress_total: int = 0,
) -> tuple[Inventory, dict[str, AudioFile]]:
    """The inventory of ``root`` and every audio file in it. Tags are read for the files whose extension
    is in ``exts`` (all the audio ones when None); the others are listed as ``skip``."""
    inv = scan_tree(root, cancel, (lambda n: on_progress(n, 0)) if on_progress else None, guard)
    if inv.truncated:
        raise RestructureError(Msg("restructure.too_many", max=MAX_FILES))
    audio_rels = sorted(
        r for r in inv.files
        if os.path.splitext(r)[1].lower() in AUDIO_EXTS and not posixpath.basename(r).startswith(".")
    )
    handled = [r for r in audio_rels if exts is None or os.path.splitext(r)[1].lower() in exts]
    handled_set = set(handled)
    counter = {"n": 0}
    lock = threading.Lock()

    def read(r: str) -> AudioFile:
        if cancel is not None and cancel.is_set():
            raise Cancelled
        a = _read_one(root, r, *inv.files[r], handled=r in handled_set)
        if r in handled_set:
            with lock:
                counter["n"] += 1
                n = counter["n"]
            if on_progress is not None:
                on_progress(progress_base + n, progress_total or len(handled))
        return a

    if on_progress is not None:
        on_progress(progress_base, progress_total or len(handled))
    # pool.map keeps the input order: the plan is the same whatever the number of workers
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        files = list(pool.map(read, audio_rels))
    return inv, {a.rel: a for a in files}


def multidisc_of(
    audio: dict[str, AudioFile], disc_re: re.Pattern[str] | None
) -> tuple[dict[str, str], dict[str, str], dict[str, bool], Callable[[AudioFile], int | None]]:
    """``(album key of each readable file, label of each album key, multidisc per album key, suggested
    disc function)``: multidisc is DISCTOTAL on a tag, or several distinct discs for the same album +
    album artist anywhere in the scanned set (a disc folder name such as "CD2" counts when DISCNUMBER
    is missing)."""
    groups: dict[str, list[AudioFile]] = defaultdict(list)
    album_of: dict[str, str] = {}
    labels: dict[str, str] = {}
    for a in audio.values():
        if a.error or a.skip:
            continue
        key = _album_key(a)
        album_of[a.rel] = key
        labels.setdefault(key, _album_label(a))
        groups[key].append(a)

    def suggested(a: AudioFile) -> int | None:
        if disc_re is None:
            return None
        return disc_number(posixpath.basename(posixpath.dirname(a.rel)), disc_re)

    multi = {k: tpl.album_is_multidisc([(a.tags, suggested(a)) for a in g]) for k, g in groups.items()}
    return album_of, labels, multi, suggested


def _disk_conflict(root: Path, new: str) -> Msg | None:
    """Why the path ``new`` (relative to ``root``) cannot be taken, looking at the disk: a file or folder
    already there, or a file in the way of a folder; case-insensitive like ``norm_key``. On a
    case-sensitive filesystem every spelling of a folder is followed (``Yuki`` and ``yuki`` both)."""
    parts = new.split("/")

    def walk(cur: Path, i: int) -> Msg | None:
        try:
            names = os.listdir(cur)
        except OSError:
            return None  # the folder does not exist (yet): nothing below it can be in the way
        for hit in sorted(n for n in names if norm_key(n) == norm_key(parts[i])):
            nxt = cur / hit
            if i == len(parts) - 1:
                return Msg("restructure.conflict_dir") if nxt.is_dir() and not nxt.is_symlink() else Msg("restructure.conflict_file")
            if not nxt.is_dir():
                return Msg("restructure.conflict_isfile", path="/".join(parts[: i + 1]))
            found = walk(nxt, i + 1)
            if found is not None:
                return found
        return None

    return walk(root, 0)


def _rebase(
    inv: Inventory, audio: dict[str, AudioFile], ctx: dict[str, PlanCtx] | None, prefix: str, base: Path
) -> tuple[Inventory, dict[str, AudioFile], dict[str, PlanCtx] | None]:
    """The same scan in the coordinates of the destination base: every path gets the ``prefix`` of the
    scanned folder, so the template (relative to the base) can send a file anywhere below it."""
    def k(r: str) -> str:
        return f"{prefix}/{r}"

    parts = prefix.split("/")
    dirs = {"/".join(parts[: i + 1]) for i in range(len(parts))} | {k(d) for d in inv.dirs}
    new_inv = Inventory(
        base, {k(r): v for r, v in inv.files.items()}, dirs, [k(r) for r in inv.symlinks], inv.truncated,
        [k(r) for r in inv.blocked],
    )
    new_audio = {k(r): replace(a, rel=k(r)) for r, a in audio.items()}
    new_ctx = {k(r): c for r, c in ctx.items()} if ctx is not None else None
    return new_inv, new_audio, new_ctx


def plan_from(
    root: Path, template: str, cfg: tpl.SanitizeConfig, inv: Inventory, audio: dict[str, AudioFile],
    disc_re: re.Pattern[str] | None = None, ctx: dict[str, PlanCtx] | None = None, prefix: str = "",
) -> Plan:
    """Where every audio file of a scanned ``root`` goes. Pure read: nothing is touched.

    ``ctx`` (derived folders): only the files in it are planned, rendered with the context of their
    FLAC. ``prefix``: the folder ``root`` sits at inside the destination base path. The template is
    relative to the base, so the plan is made in base coordinates (the plan's ``root`` is the base, paths
    carry the prefix): a file may move anywhere below the base, and a target outside the scanned folder is
    checked against the disk."""
    token = _token(root, template, cfg.signature(), inv)
    scope = prefix
    if prefix:
        base = root
        for _ in prefix.split("/"):
            base = base.parent
        inv, audio, ctx = _rebase(inv, audio, ctx, prefix, base)
        root = base
    files = [a for a in audio.values() if not a.skip]
    unreadable = {a.rel: a.error for a in files if a.error}
    if ctx is None:
        album_of, labels, multi, suggested = multidisc_of(audio, disc_re)
        planned = [a for a in files if not a.error]
    else:
        album_of = {r: c.album_key for r, c in ctx.items()}
        labels = {c.album_key: c.album_label for c in ctx.values()}
        planned = [a for a in files if not a.error and a.rel in ctx]

    candidates: dict[str, str] = {}
    in_place: list[str] = []
    missing: dict[str, list[str]] = {}
    outside: dict[str, tuple[str, str]] = {}
    for a in planned:
        if ctx is None:
            tctx = tpl.TemplateContext(
                tags=a.tags, multidisc=multi[album_of[a.rel]], ext=a.ext, provider="",
                samplerate=a.samplerate, bitdepth=a.bitdepth, suggested_disc=suggested(a),
            )
        else:
            c = ctx[a.rel]
            tctx = tpl.TemplateContext(
                tags=c.tags, orig_tags=c.orig_tags, multidisc=c.multidisc, ext=a.ext, provider="",
                samplerate=c.samplerate, bitdepth=c.bitdepth, suggested_disc=c.suggested_disc,
            )
        new, errors, _warnings = planner.render_output(template, tctx, cfg, a.ext)
        if errors:
            missing[a.rel] = errors
            continue
        if scope and (new.startswith(("/", "../")) or new == ".."):  # safety net: never leave the base
            outside[a.rel] = (new, Msg("restructure.outside_folder", folder=str(root)))
            continue
        if new == a.rel:
            in_place.append(a.rel)
        else:
            candidates[a.rel] = new

    # conflicts: the path is taken by a file that does not move, or by another moved file
    occupied = {norm_key(r) for r in inv.files if r not in candidates}
    dir_keys = {norm_key(d) for d in inv.dirs}
    claim: dict[str, list[str]] = defaultdict(list)
    for old, new in candidates.items():
        claim[norm_key(new)].append(old)
    conflicts: dict[str, tuple[str, str]] = {}
    for old, new in sorted(candidates.items()):
        k = norm_key(new)
        parts = new.split("/")
        reason = None
        if k in occupied:
            reason = Msg("restructure.conflict_file")
        elif len(claim[k]) > 1:
            others = [o for o in claim[k] if o != old]
            reason = Msg("restructure.conflict_same", other=others[0])
        elif k in dir_keys:
            reason = Msg("restructure.conflict_dir")
        else:
            for i in range(1, len(parts)):
                pk = norm_key("/".join(parts[:i]))
                if pk in occupied:
                    reason = Msg("restructure.conflict_isfile", path="/".join(parts[:i]))
                    break
        if reason is None and scope and not new.startswith(scope + "/"):
            reason = _disk_conflict(root, new)  # outside the scanned folder: only the disk knows
        if reason:
            conflicts[old] = (new, reason)
    conflicts.update(outside)
    new_path = {o: n for o, n in candidates.items() if o not in conflicts}

    # folders that differ only by case would be twins on a case-sensitive filesystem
    spellings: dict[str, set[str]] = defaultdict(set)
    for n in new_path.values():
        parts = n.split("/")[:-1]
        for i in range(len(parts)):
            spellings[norm_key("/".join(parts[: i + 1]))].add("/".join(parts[: i + 1]))
    for d in inv.dirs:
        if norm_key(d) in spellings:
            spellings[norm_key(d)].add(d)
    case_warnings = [
        Msg("restructure.case_twins", list=", ".join(sorted(v)))
        for v in spellings.values() if len(v) > 1
    ]
    return Plan(
        root, template, token, inv, audio, new_path, album_of, labels, sorted(in_place), missing,
        conflicts, unreadable, sorted(case_warnings), scope=scope,
    )


def build_plan(
    root: Path, template: str, cfg: tpl.SanitizeConfig, disc_re: re.Pattern[str] | None = None,
    workers: int = 4, cancel: threading.Event | None = None,
    on_progress: Callable[[int, int], None] | None = None, guard: dst.Guard | None = None,
) -> Plan:
    """Scan ``root`` and compute where every audio file goes. Pure read: nothing is touched."""
    if (err := tpl.validate(template)) is not None:
        raise RestructureError(Msg("restructure.template_invalid", error=err.msg))
    if not template.strip():
        raise RestructureError(Msg("restructure.template_empty"))
    inv, audio = scan_audio(root, workers, cancel, on_progress, guard)
    return plan_from(root, template, cfg, inv, audio, disc_re)


# ------------------------------------------------------------------ related files


def _classify(name: str) -> str | None:
    low = name.lower()
    if name.startswith("."):
        return None
    if name == MANIFEST_NAME:
        return "manifest"
    ext = os.path.splitext(low)[1]
    if ext == PLAYLIST_EXT:
        return "playlist"
    if ext in CHECKSUM_EXTS:
        return "checksum"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in EXTRA_EXTS:
        return "extra"
    return None


def compute_related(plan: Plan, selected: set[str]) -> tuple[list[RelatedMove], dict[str, str]]:
    """The related files that follow the albums of the ``selected`` audio files, and the folder
    mapping ``old folder -> new folder``.

    A folder with audio files qualifies when *all* of them move and land in one single new
    folder. A folder with no audio of its own (the album folder above ``CD1``/``CD2``) qualifies
    when all the audio below it belongs to one album, moves, and the new folders have a common
    parent that is not the chosen folder itself; the files follow to that parent."""
    moving = {r for r in selected if r in plan.new_path}
    direct: dict[str, list[str]] = defaultdict(list)
    subtree: dict[str, list[str]] = defaultdict(list)
    for rel in plan.audio:
        d = posixpath.dirname(rel)
        direct[d].append(rel)
        while d:
            d = posixpath.dirname(d)
            subtree[d].append(rel)
    by_dir: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for rel in plan.inv.files:
        name = posixpath.basename(rel)
        if os.path.splitext(name)[1].lower() in AUDIO_EXTS:
            continue
        if (kind := _classify(name)) is not None:
            by_dir[posixpath.dirname(rel)].append((rel, kind))

    folder_map: dict[str, str] = {}
    out: list[RelatedMove] = []
    for d in sorted(by_dir):
        if direct.get(d):
            s = [r for r in direct[d] if r in moving]
            if not s:
                continue
            targets = {posixpath.dirname(plan.new_path[r]) for r in s}
            if len(s) != len(direct[d]) and targets != {d}:
                continue
            if len(targets) != 1:
                continue
            target = next(iter(targets))
        else:
            s = subtree.get(d, [])
            if not s or not all(r in moving for r in s) or len({plan.album_of[r] for r in s}) != 1:
                continue
            dirs = [posixpath.dirname(plan.new_path[r]) for r in s]
            target = posixpath.commonpath(dirs) if all(dirs) else ""
            if not target:
                continue
        if target != d:
            folder_map[d] = target
        album = plan.album_of[s[0]]
        for rel, kind in by_dir[d]:
            if target == d and kind not in ("playlist", "manifest", "checksum"):
                continue
            out.append(RelatedMove(rel, posixpath.join(target, posixpath.basename(rel)) if target else posixpath.basename(rel), kind, album))

    # conflicts of the related files: never over something that stays, or over another moved file
    leaving = {m.src for m in out} | moving
    occupied = {norm_key(r) for r in plan.inv.files if r not in leaving}
    taken = {norm_key(plan.new_path[r]) for r in moving}
    for m in out:
        k = norm_key(m.dst)
        if k in occupied or (
            plan.scope and not m.dst.startswith(plan.scope + "/") and _disk_conflict(plan.root, m.dst) is not None
        ):
            m.skip = Msg("restructure.skip_exists")
        elif k in taken:
            m.skip = Msg("restructure.skip_same")
        else:
            taken.add(k)
    return out, folder_map


# ------------------------------------------------------------------ playlist / manifest rewriting


def _new_ref(old_dir: str, new_dir: str, line: str, moved: dict[str, str]) -> str:
    """The reference ``line`` of a file that sat in ``old_dir`` and goes to ``new_dir``, pointing
    at the same file wherever it is now."""
    target = posixpath.normpath(posixpath.join(old_dir, line.replace("\\", "/")))
    target = moved.get(target, target)
    return posixpath.relpath(target, new_dir or ".")


def rewrite_playlist(text: str, old_dir: str, new_dir: str, moved: dict[str, str]) -> tuple[str, int]:
    """``(new text, changed lines)``: every entry (a relative path) is made relative to the new
    folder and follows the files that moved. Comments, absolute paths and URLs are kept. A UTF-8 BOM
    at the start is kept aside while parsing and written back."""
    if text.startswith("\ufeff"):
        body, n = rewrite_playlist(text[1:], old_dir, new_dir, moved)
        return "\ufeff" + body, n
    out: list[str] = []
    changed = 0
    for raw in text.splitlines(keepends=True):
        body = raw.rstrip("\r\n")
        eol = raw[len(body):]
        s = body.strip()
        if not s or s.startswith("#") or s.startswith("/") or "://" in s or re.match(r"^[A-Za-z]:[\\/]", s):
            out.append(raw)
            continue
        new = _new_ref(old_dir, new_dir, s, moved)
        if new != s:
            changed += 1
        out.append(new + eol)
    return "".join(out), changed


def rewrite_checksum(text: str, kind: str, old_dir: str, new_dir: str, moved: dict[str, str]) -> tuple[str, int]:
    """``(new text, changed lines)`` of a ``.ffp`` (``name:md5``) or ``.md5`` (``md5  name``) file: the
    names are relative to the file's folder, so they are made relative to the new folder and follow
    the audio files that moved. Comments, blank and unparsable lines are kept as they are."""
    bom = text.startswith("\ufeff")
    body = text[1:] if bom else text
    out: list[str] = []
    changed = 0
    for raw in body.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        eol = raw[len(line):]
        if kind == "ffp":
            m = re.match(r"^(.+?)(:[0-9a-fA-F]{32})$", line)
            name, head, tail = (m.group(1), "", m.group(2)) if m else ("", "", "")
        else:
            m = re.match(r"^([0-9a-fA-F]{32}[ ][ *])(.+)$", line)
            name, head, tail = (m.group(2), m.group(1), "") if m else ("", "", "")
        if not m or name.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", name):
            out.append(raw)
            continue
        new = _new_ref(old_dir, new_dir, name, moved)
        if new != name:
            changed += 1
        out.append(f"{head}{new}{tail}{eol}")
    return ("\ufeff" if bom else "") + "".join(out), changed


def rewrite_manifest(data: bytes, old_dir: str, new_dir: str, moved: dict[str, str]) -> tuple[bytes, int]:
    doc = json.loads(data.decode("utf-8"))
    changed = 0
    for f in doc.get("files", []):
        p = f.get("path")
        if isinstance(p, str) and p and not p.startswith("/"):
            new = _new_ref(old_dir, new_dir, p, moved)
            if new != p:
                f["path"] = new
                changed += 1
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"), changed


# ------------------------------------------------------------------ file operations


class Cancelled(Exception):
    pass


def _sha256(path: Path, cancel: threading.Event) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            if cancel.is_set():
                raise Cancelled
            h.update(chunk)
    return h.hexdigest()


# link() errors that only mean "this filesystem has no hard links": fall back to check + rename
_NO_LINK = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL, errno.EMLINK}


def _publish_new(tmp: Path, dstp: Path) -> None:
    """Give the file ``tmp`` the name ``dstp`` without ever replacing an existing file: a hard link
    fails atomically when the name is taken (then ``tmp`` is removed). Filesystems without hard
    links fall back to check + rename (not atomic, but still never knowingly overwriting)."""
    try:
        os.link(tmp, dstp)
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in _NO_LINK:
            raise
        if os.path.lexists(dstp):
            raise FileExistsError(str(dstp)) from None
        os.replace(tmp, dstp)
        return
    os.unlink(tmp)


def copy_verify_delete(src: Path, dstp: Path, cancel: threading.Event) -> None:
    """Across filesystems: copy to a temporary file next to the target, check size and sha256 of
    the copy against the original, publish it under its name and only then delete the original."""
    tmp = dstp.parent / f".flacflow-{uuid.uuid4().hex[:12]}.part"
    try:
        h = hashlib.sha256()
        with open(src, "rb") as fi, open(tmp, "xb") as fo:
            while chunk := fi.read(CHUNK):
                if cancel.is_set():
                    raise Cancelled
                h.update(chunk)
                fo.write(chunk)
            fo.flush()
            os.fsync(fo.fileno())
        if os.path.getsize(tmp) != os.path.getsize(src):
            raise LocalizedOSError(Msg("restructure.copy_incomplete"))
        if _sha256(tmp, cancel) != h.hexdigest():
            raise LocalizedOSError(Msg("restructure.copy_sha"))
        with contextlib.suppress(OSError):
            st = os.stat(src)
            os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        _publish_new(tmp, dstp)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    os.unlink(src)


def move_file(src: Path, dstp: Path, cancel: threading.Event) -> str:
    """Move one file without ever overwriting: ``rename`` on the same filesystem, copy -> verify ->
    delete otherwise. Returns ``rename`` or ``copy``. The only existing target accepted is the same
    file under a name that differs by case / Unicode form (a case-only rename); two hard links of
    one inode are two files and the target is taken."""
    case_only = False
    if os.path.lexists(dstp):
        with contextlib.suppress(OSError):
            case_only = (
                os.path.samefile(src, dstp) and str(src) != str(dstp) and norm_key(str(src)) == norm_key(str(dstp))
            )
        if not case_only:
            raise FileExistsError(str(dstp))
    dstp.parent.mkdir(parents=True, exist_ok=True)
    try:
        if case_only:
            os.rename(src, dstp)
        else:
            _link_move(src, dstp)
        return "rename"
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    copy_verify_delete(src, dstp, cancel)
    return "copy"


def _link_move(src: Path, dstp: Path) -> None:
    """Same-filesystem move that fails atomically when the target name is taken (link + unlink);
    plain ``rename`` where hard links are not supported."""
    try:
        os.link(src, dstp, follow_symlinks=False)
    except FileExistsError:
        raise
    except NotImplementedError:
        os.rename(src, dstp)
        return
    except OSError as exc:
        if exc.errno not in _NO_LINK:
            raise
        os.rename(src, dstp)
        return
    try:
        os.unlink(src)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(dstp)
        raise


def write_new(dstp: Path, data: bytes) -> None:
    """Create ``dstp`` with ``data`` (exclusive: an existing file is never touched)."""
    dstp.parent.mkdir(parents=True, exist_ok=True)
    with open(dstp, "xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


# ------------------------------------------------------------------ profile mode (DESIGN 18.3)

FLAC_ROOT = "flac"
PREVIEW_PHASES = ("scan", "pair", "plan")


@dataclass
class DerivedRoot:
    spec: st.DestSpec
    folder: Path
    prefix: str  # where the folder sits inside the destination base path ("" = it is the base)
    template: str

    @property
    def name(self) -> str:
        return self.spec.name


@dataclass
class ProfileJob:
    """A resolved request of the unified tool: the profile gives templates and writing options, the
    FLAC folder is the source of truth, each derived folder is paired with it."""

    profile_name: str
    flac_dir: Path
    flac_template: str
    flac_prefix: str
    flac_intl_titles: IntlMode
    intl_format: str
    derived: list[DerivedRoot]
    update_tags: bool
    apply_structure: bool
    fingerprint: str  # the profile options that change the plan (hashed into the token)

    def roots(self) -> list[tuple[str, Path, str]]:
        return [(FLAC_ROOT, self.flac_dir, self.flac_template), *((d.name, d.folder, d.template) for d in self.derived)]


def _prefix(settings: Settings, guard: dst.Guard, cfg: Any, dest: str, folder: Path) -> str:
    """Path of ``folder`` inside the base path of ``dest`` ("" when it is the base, or lies outside it:
    then the folder itself is the base)."""
    try:
        base, _err = dst.validate_base(settings, guard, cfg.base_path, dest)
    except Exception:  # noqa: BLE001 - no default base: the folder is the base
        base = None
    if base is None or not dst.inside(base, folder.resolve()) or folder.resolve() == base:
        return ""
    return folder.resolve().relative_to(base).as_posix()


def resolve_job(
    session: Any, settings: Settings, guard: dst.Guard, *, profile_id: int, flac_path: str,
    derived: list[tuple[str, str]], update_tags: bool, apply_structure: bool,
) -> ProfileJob:
    """Validate a request of the unified tool against the profile and the Guard."""
    from ..db.models import EncoderProfile, ExportProfile
    from .export.profiles import Mp3Config, get_intl_format, load_configs

    if not update_tags and not apply_structure:
        raise RestructureError(Msg("restructure.nothing_to_do"))
    if update_tags and not derived:
        raise RestructureError(Msg("restructure.tags_need_derived"))
    profile = session.get(ExportProfile, profile_id)
    if profile is None:
        raise RestructureError(Msg("restructure.no_profile"))
    cfgs = load_configs(profile)
    flac_dir = safe_folder(settings, guard, flac_path)
    seen: set[str] = set()
    roots: list[DerivedRoot] = []
    intl_format = get_intl_format(session)
    for dest, raw in derived:
        if dest not in ("mp3", "opus", "flac_lite") or dest in seen:
            raise RestructureError(Msg("restructure.derived_invalid", dest=dest))
        seen.add(dest)
        folder = safe_folder(settings, guard, raw)
        spec = st.DestSpec(dest, cfgs[dest], source_intl_titles=cfgs[FLAC_ROOT].intl_titles, intl_format=intl_format)
        if dest == "mp3":
            assert isinstance(cfgs["mp3"], Mp3Config)
            enc = session.get(EncoderProfile, cfgs["mp3"].encoder_profile_id) if cfgs["mp3"].encoder_profile_id else None
            if enc is None and update_tags:
                raise RestructureError(Msg("restructure.mp3_no_encoder"))
            if enc is not None:
                if update_tags and not cfgs["mp3"].supports_artist_mode(enc.id3_version):
                    raise RestructureError(Msg("profile.artist_requires_v24"))
                spec.id3_version, spec.id3v1 = enc.id3_version, bool(enc.id3v1)
        roots.append(DerivedRoot(spec, folder, _prefix(settings, guard, cfgs[dest], dest, folder), cfgs[dest].template))
    everything = [flac_dir, *(r.folder for r in roots)]
    for i, pa in enumerate(everything):
        for pb in everything[i + 1:]:
            ra, rb = pa.resolve(), pb.resolve()
            if dst.inside(ra, rb) or dst.inside(rb, ra):
                raise RestructureError(Msg("restructure.derived_overlap", a=str(pa), b=str(pb)))
    flac_cfg = cfgs["flac"]
    snapshot = {
        "profile": profile.id,
        "cfgs": {n: cfgs[n].model_dump() for n in ("flac", *seen)},
        "id3": {r.name: [r.spec.id3_version, r.spec.id3v1] for r in roots},
        "intl_format": intl_format,
    }
    return ProfileJob(
        profile.name, flac_dir, flac_cfg.template, _prefix(settings, guard, flac_cfg, "flac", flac_dir),
        flac_cfg.intl_titles, intl_format, roots, update_tags, apply_structure, json.dumps(snapshot, sort_keys=True, default=str),
    )


@dataclass
class Pair:
    dest: str
    flac: str  # rel in the FLAC folder
    derived: str  # rel in the derived folder
    by: str  # path | tags


@dataclass
class Pairing:
    pairs: dict[str, list[Pair]] = field(default_factory=dict)  # dest -> pairs
    unmatched: list[dict[str, Any]] = field(default_factory=list)  # {root, path, reason}
    flacs_without: list[dict[str, Any]] = field(default_factory=list)  # {root, path}


def _pair_key(tags: T.Tags) -> tuple[str, str, int, int] | None:
    album = (T.get_first(tags, "ALBUM") or "").strip()
    track = T.leading_int(T.get_first(tags, "TRACKNUMBER"))
    if not album or track is None:
        return None
    artist = (T.get_first(tags, "ALBUMARTIST") or T.get_first(tags, "ARTIST") or "").strip()
    return (norm_key(artist), norm_key(album), T.leading_int(T.get_first(tags, "DISCNUMBER")) or 1, track)


def pair_files(
    job: ProfileJob, cfg: tpl.SanitizeConfig, flac_audio: dict[str, AudioFile], ctxs: dict[str, PlanCtx],
    derived_audio: dict[str, dict[str, AudioFile]],
    derived_ctxs: dict[str, dict[str, PlanCtx]],
) -> Pairing:
    """Pair every derived file with its FLAC: first by the path the destination template gives the FLAC's
    tags, then by (album artist, album, disc, track). A FLAC claimed twice leaves both files unmatched."""
    out = Pairing()
    flacs = {r: a for r, a in flac_audio.items() if not a.skip and not a.error}
    for root in job.derived:
        ext = next(iter(root.spec.exts)).lstrip(".")
        flac_keys: dict[tuple[str, str, int, int], list[str]] = defaultdict(list)
        by_path: dict[str, list[str]] = defaultdict(list)
        for r in flacs:
            c = derived_ctxs[root.name][r]
            for k in {_pair_key(ctxs[r].tags), _pair_key(c.tags), _pair_key(c.orig_tags or c.tags)}:
                if k is not None:
                    flac_keys[k].append(r)
            tctx = tpl.TemplateContext(
                tags=c.tags, orig_tags=c.orig_tags, multidisc=c.multidisc, ext=ext, provider="", samplerate=c.samplerate,
                bitdepth=c.bitdepth, suggested_disc=c.suggested_disc,
            )
            new, errors, _w = planner.render_output(root.template, tctx, cfg, ext)
            if not errors:
                by_path[norm_key(new)].append(r)
        chosen: dict[str, tuple[str, str]] = {}  # derived rel -> (flac rel, by)
        reasons: dict[str, str] = {}
        for rel, a in derived_audio[root.name].items():
            if a.skip or a.error:
                continue
            full = f"{root.prefix}/{rel}" if root.prefix else rel
            hit = by_path.get(norm_key(full), [])
            if len(hit) == 1:
                chosen[rel] = (hit[0], "path")
                continue
            if len(hit) > 1:
                reasons[rel] = Msg("restructure.reason_ambiguous")
                continue
            k = _pair_key(a.tags)
            cands = flac_keys.get(k, []) if k is not None else []
            if len(cands) == 1:
                chosen[rel] = (cands[0], "tags")
            elif len(cands) > 1:
                reasons[rel] = Msg("restructure.reason_ambiguous")
            else:
                reasons[rel] = Msg("restructure.reason_none")
        claims: dict[str, list[str]] = defaultdict(list)
        for rel, (fr, _by) in chosen.items():
            claims[fr].append(rel)
        paired: list[Pair] = []
        for rel, (fr, by) in sorted(chosen.items()):
            if len(claims[fr]) > 1:
                reasons[rel] = Msg("restructure.reason_ambiguous")
            else:
                paired.append(Pair(root.name, fr, rel, by))
        out.pairs[root.name] = sorted(paired, key=lambda p: p.flac)
        out.unmatched += [{"root": root.name, "path": r, "reason": why} for r, why in sorted(reasons.items())]
        have = {p.flac for p in paired}
        out.flacs_without += [{"root": root.name, "path": r} for r in sorted(flacs) if r not in have]
    return out


@dataclass
class UpdateItem:
    id: str
    dest: str
    flac: str
    derived: str
    diff: st.TagDiff


@dataclass
class Bundle:
    """The plan of the unified tool: one plan per root, the pairing and the tag differences."""

    job: ProfileJob
    token: str
    invs: dict[str, Inventory]
    plans: dict[str, Plan]  # root name -> move plan (empty without ``apply_structure``)
    audio: dict[str, dict[str, AudioFile]]
    flac_plan: Plan
    pairing: Pairing
    updates: dict[str, UpdateItem]  # id -> a tag write
    uptodate: dict[tuple[str, str], str]  # (dest, flac rel) -> derived rel
    pair_of: dict[tuple[str, str], Pair]  # (dest, flac rel) -> pair

    @property
    def root(self) -> Path:
        return self.job.flac_dir

    @property
    def movable(self) -> dict[str, tuple[str, str]]:
        """Selectable move id -> (root name, old rel)."""
        return {f"move:{n}:{r}": (n, r) for n, p in self.plans.items() for r in p.new_path}

    def view(self) -> dict[str, Any]:
        job = self.job
        albums: dict[str, dict[str, Any]] = {}
        flac_plan = self.flac_plan

        def album(key: str) -> dict[str, Any]:
            return albums.setdefault(key, {"key": key, "label": flac_plan.labels.get(key, key), "files": [], "related": []})

        rel_by_root: dict[str, list[RelatedMove]] = {}
        update_of = {(u.dest, u.flac): u for u in self.updates.values()}
        for n, p in self.plans.items():
            rel_by_root[n], _ = compute_related(p, set(p.new_path))
        flac_rels = sorted(r for r, a in self.audio[FLAC_ROOT].items() if not a.skip and not a.error)
        def at(prefix: str, rel: str) -> str:  # a path in the coordinates of the plan (the destination base)
            return f"{prefix}/{rel}" if prefix else rel

        for fr in flac_rels:
            key = flac_plan.album_of.get(at(job.flac_prefix, fr))
            if key is None:
                continue
            a = album(key)
            pfr = at(job.flac_prefix, fr)
            if job.apply_structure and pfr in flac_plan.new_path:
                a["files"].append({"id": f"move:{FLAC_ROOT}:{pfr}", "kind": "move", "root": FLAC_ROOT,
                                   "from": pfr, "to": flac_plan.new_path[pfr]})
            for root in job.derived:
                pr = self.pair_of.get((root.name, fr))
                if pr is None:
                    continue
                if job.update_tags:
                    upd = update_of.get((root.name, fr))
                    if upd is not None:
                        a["files"].append({"id": upd.id, "kind": "tags", "root": root.name, "path": pr.derived,
                                           "paired": pr.by, **upd.diff.view()})
                    else:
                        a["files"].append({"id": None, "kind": "uptodate", "root": root.name, "path": pr.derived,
                                           "paired": pr.by})
                p = self.plans.get(root.name)
                pd = at(root.prefix, pr.derived)
                if p is not None and pd in p.new_path:
                    a["files"].append({"id": f"move:{root.name}:{pd}", "kind": "move", "root": root.name,
                                       "from": pd, "to": p.new_path[pd]})
        for n, rels in rel_by_root.items():
            for r in rels:
                if r.album in albums:
                    albums[r.album]["related"].append({**r.view(), "root": n})
        ordered = sorted(albums.values(), key=lambda x: str(x["label"]).casefold())
        ordered = [x for x in ordered if x["files"] or x["related"]]

        def merged(name: str) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for n, p in self.plans.items():
                if name == "in_place":
                    out += [{"root": n, "path": x} for x in p.in_place]
                elif name == "missing":
                    out += [{"root": n, "path": x, "reasons": r} for x, r in sorted(p.missing.items())]
                elif name == "conflicts":
                    out += [{"root": n, "path": x, "to": t, "reason": w} for x, (t, w) in sorted(p.conflicts.items())]
            return out

        unreadable = [
            {"root": n, "path": r, "error": a.error}
            for n, files in self.audio.items() for r, a in sorted(files.items()) if a.error
        ]
        in_place, missing, conflicts = merged("in_place"), merged("missing"), merged("conflicts")
        related_all = [r for rs_ in rel_by_root.values() for r in rs_]
        n_tags = len(self.updates) if job.update_tags else 0
        return {
            "token": self.token,
            "mode": "profile",
            "root": str(job.flac_dir),
            "template": job.flac_template,
            "profile": job.profile_name,
            "update_tags": job.update_tags,
            "apply_structure": job.apply_structure,
            "roots": [{"name": n, "path": str(p)} for n, p, _t in job.roots()],
            "albums": ordered,
            "in_place": in_place[:MAX_LISTED],
            "missing": missing[:MAX_LISTED],
            "conflicts": conflicts[:MAX_LISTED],
            "unreadable": unreadable[:MAX_LISTED],
            "unmatched": self.pairing.unmatched[:MAX_LISTED],
            "flacs_without": self.pairing.flacs_without[:MAX_LISTED],
            "warnings": [w for p in self.plans.values() for w in p.case_warnings],
            "totals": {
                "audio": len(flac_rels),
                "movable": sum(len(p.new_path) for p in self.plans.values()),
                "albums": len(ordered),
                "in_place": len(in_place),
                "missing": len(missing),
                "conflicts": len(conflicts),
                "unreadable": len(unreadable),
                "related": sum(1 for r in related_all if r.skip is None),
                "related_skipped": sum(1 for r in related_all if r.skip is not None),
                "symlinks_skipped": sum(len(i.symlinks) for i in self.invs.values()),
                "pairs": sum(len(v) for v in self.pairing.pairs.values()),
                "tags": n_tags,
                "tags_uptodate": len(self.uptodate) if job.update_tags else 0,
                "unmatched": len(self.pairing.unmatched),
                "flacs_without": len(self.pairing.flacs_without),
            },
        }


def _bundle_token(job: ProfileJob, repl: dict[str, str], invs: dict[str, Inventory]) -> str:
    h = hashlib.sha256()
    h.update(json.dumps([
        job.fingerprint, job.update_tags, job.apply_structure, repl,
        [(n, str(p), t) for n, p, t in job.roots()], job.flac_prefix, [d.prefix for d in job.derived],
    ], sort_keys=True).encode())
    for n in sorted(invs):
        h.update(f"\x03{n}".encode())
        _inv_digest(h, invs[n])
    return h.hexdigest()


def build_bundle(
    job: ProfileJob, cfg: tpl.SanitizeConfig, disc_re: re.Pattern[str] | None = None, workers: int = 4,
    cancel: threading.Event | None = None, on_progress: Callable[[int, int], None] | None = None,
    guard: dst.Guard | None = None, set_phase: Callable[[str], None] | None = None,
) -> Bundle:
    """Scan every root, pair the derived files with their FLACs and compute the tag differences and the
    moves. Pure read: nothing is touched."""
    phase = set_phase or (lambda _p: None)
    for _n, _p, template in job.roots():
        if (err := tpl.validate(template)) is not None:
            raise RestructureError(Msg("restructure.template_invalid", error=err.msg))
        if not template.strip():
            raise RestructureError(Msg("restructure.template_empty"))
    phase("scan")
    invs: dict[str, Inventory] = {}
    audio: dict[str, dict[str, AudioFile]] = {}
    invs[FLAC_ROOT], audio[FLAC_ROOT] = scan_audio(
        job.flac_dir, workers, cancel, on_progress, guard, frozenset({".flac"}),
    )
    for d in job.derived:
        invs[d.name], audio[d.name] = scan_audio(d.folder, workers, cancel, on_progress, guard, d.spec.exts)
    phase("pair")
    if on_progress is not None:
        on_progress(0, 0)
    album_of, labels, multi, suggested = multidisc_of(audio[FLAC_ROOT], disc_re)
    ctxs = {
        r: PlanCtx(a.tags, multi[album_of[r]], suggested(a), a.samplerate, a.bitdepth, album_of[r], labels[album_of[r]])
        for r, a in audio[FLAC_ROOT].items() if r in album_of
    }
    derived_ctxs: dict[str, dict[str, PlanCtx]] = {}
    for d in job.derived:
        derived_ctxs[d.name] = {}
        for rel, ctx in ctxs.items():
            tags, original = st.path_tags(ctx.tags, d.spec)
            derived_ctxs[d.name][rel] = replace(ctx, tags=tags, orig_tags=original)
    pairing = pair_files(job, cfg, audio[FLAC_ROOT], ctxs, audio, derived_ctxs)
    pair_of = {(p.dest, p.flac): p for ps in pairing.pairs.values() for p in ps}
    phase("plan")
    plans: dict[str, Plan] = {}
    flac_ctx: dict[str, PlanCtx] = {}
    for rel, ctx in ctxs.items():
        originals = source_names(ctx.tags, job.flac_intl_titles, job.intl_format)
        # The FLAC keeps its actual primary tags, while explicit variables can use both names.
        tags = {**originals, **ctx.tags}
        flac_ctx[rel] = replace(ctx, tags=tags, orig_tags=originals)
    flac_plan = plan_from(
        job.flac_dir, job.flac_template, cfg, invs[FLAC_ROOT], audio[FLAC_ROOT], disc_re, flac_ctx, job.flac_prefix,
    )
    if job.apply_structure:
        plans[FLAC_ROOT] = flac_plan
        for d in job.derived:
            ctx = {p.derived: derived_ctxs[d.name][p.flac] for p in pairing.pairs[d.name]}
            plans[d.name] = plan_from(d.folder, d.template, cfg, invs[d.name], audio[d.name], None, ctx, d.prefix)
    updates: dict[str, UpdateItem] = {}
    uptodate: dict[tuple[str, str], str] = {}
    if job.update_tags:
        work = [(d, p) for d in job.derived for p in pairing.pairs[d.name]]
        sources: dict[str, st.FlacSource] = {}
        lock = threading.Lock()
        done = {"n": 0}

        def one(item: tuple[DerivedRoot, Pair]) -> tuple[DerivedRoot, Pair, st.TagDiff]:
            d, p = item
            if cancel is not None and cancel.is_set():
                raise Cancelled
            with lock:
                src = sources.get(p.flac)
            if src is None:
                src = st.read_flac_source(job.flac_dir / p.flac)
                with lock:  # one FLAC feeds every destination: its (big) pictures are not kept for long
                    sources[p.flac] = src
            try:
                diff = st.compare(d.spec, src, d.folder / p.derived)
            except OriginalTagConflict as exc:
                raise RestructureError(error_msg(exc)) from exc
            with lock:
                done["n"] += 1
                n = done["n"]
                if n % 50 == 0 or n == len(work):
                    sources.clear()
            if on_progress is not None:
                on_progress(n, len(work))
            return d, p, diff

        if on_progress is not None:
            on_progress(0, len(work))
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for d, p, diff in pool.map(one, work):
                if diff:
                    uid = f"tags:{d.name}:{p.derived}"
                    updates[uid] = UpdateItem(uid, d.name, p.flac, p.derived, diff)
                else:
                    uptodate[(d.name, p.flac)] = p.derived
    token = _bundle_token(job, cfg.signature(), invs)
    return Bundle(job, token, invs, plans, audio, flac_plan, pairing, updates, uptodate, pair_of)


# ------------------------------------------------------------------ the job


@dataclass
class RestructureManager:
    settings: Settings
    engine: Engine
    bus: EventBus
    _thread: threading.Thread | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _start_lock: threading.Lock = field(default_factory=threading.Lock)
    _total: int = 0
    _done: int = 0
    _counts: Counter = field(default_factory=Counter)
    _folder: str = ""
    _active: bool = False
    _report: dict[str, Any] | None = None
    _last_emit: float = 0.0
    _phase: str = "move"  # scan | pair | plan (the preview job) | tags | move (the run)
    _plan: Plan | Bundle | None = None
    _view: dict[str, Any] | None = None
    _preview_error: Any = None
    _preview_cancelled: bool = False

    # -------------------------------------------------------------- queries

    def is_running(self) -> bool:
        return self._active

    def progress(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._active, "done": self._done, "total": self._total,
                "counts": dict(self._counts), "folder": self._folder,
                "has_report": self._report is not None, "phase": self._phase,
                "has_preview": self._view is not None, "preview_error": self._preview_error,
                "preview_cancelled": self._preview_cancelled,
            }

    def preview_view(self) -> dict[str, Any] | None:
        with self._lock:
            return self._view

    def report(self) -> dict[str, Any] | None:
        with self._lock:
            return self._report

    # -------------------------------------------------------------- control

    def start_preview(
        self, root: Path, template: str, cfg: tpl.SanitizeConfig, disc_re: re.Pattern[str] | None,
        guard: dst.Guard | None = None,
    ) -> None:
        """Start the scan that builds the plan (a cancellable background job; read only)."""
        if (err := tpl.validate(template)) is not None:
            raise RestructureError(Msg("restructure.template_invalid", error=err.msg))
        if not template.strip():
            raise RestructureError(Msg("restructure.template_empty"))

        def build(cancel: threading.Event, progress: Callable[[int, int], None], _phase: Callable[[str], None]) -> Any:
            return build_plan(
                root, template, cfg, disc_re, workers=max(1, self.settings.max_encoders),
                cancel=cancel, on_progress=progress, guard=guard,
            )

        self._begin_scan(str(root), build)

    def start_preview_job(
        self, job: ProfileJob, cfg: tpl.SanitizeConfig, disc_re: re.Pattern[str] | None, guard: dst.Guard | None = None,
    ) -> None:
        """The same for the unified tool: scan the FLAC and derived folders, pair, diff (read only)."""

        def build(cancel: threading.Event, progress: Callable[[int, int], None], phase: Callable[[str], None]) -> Any:
            return build_bundle(
                job, cfg, disc_re, workers=max(1, self.settings.max_encoders), cancel=cancel,
                on_progress=progress, guard=guard, set_phase=phase,
            )

        self._begin_scan(str(job.flac_dir), build)

    def _begin_scan(self, folder: str, build: Callable[..., Any]) -> None:
        with self._start_lock:
            if self.is_running():
                raise RestructureBusy(Msg("restructure.busy"))
            self._cancel = threading.Event()
            with self._lock:
                self._total, self._done, self._counts = 0, 0, Counter()
                self._folder, self._active, self._phase = folder, True, "scan"
                self._plan = self._view = self._preview_error = None
                self._preview_cancelled = False
            self._thread = threading.Thread(
                target=self._scan, args=(build, self._cancel), name="restructure-scan", daemon=True,
            )
            self._thread.start()
        self.bus.publish("restructure.started", {"phase": "scan"})
        self._emit(force=True)

    def _scan(self, build: Callable[..., Any], cancel: threading.Event) -> None:
        def progress(done: int, total: int) -> None:
            with self._lock:
                self._done, self._total = done, total
            self._emit()

        def phase(name: str) -> None:
            with self._lock:
                self._phase = name
            self._emit(force=True)

        plan: Any = None
        err: str | None = None
        try:
            plan = build(cancel, progress, phase)
            view = plan.view()
        except Cancelled:
            plan = None
        except RestructureError as exc:
            plan, err = None, exc.msg
        except Exception as exc:  # noqa: BLE001
            plan, err = None, Msg("error.exception", type=type(exc).__name__, error=str(exc))
        with self._lock:
            if plan is not None and not cancel.is_set():
                self._plan, self._view = plan, view
            self._preview_error = err
            self._preview_cancelled = cancel.is_set()
            self._active = False
        self._emit(force=True)
        self.bus.publish("restructure.finished", {"phase": "scan", "cancelled": cancel.is_set()})

    def start(
        self, root: Path, template: str, cfg: tpl.SanitizeConfig, token: str, files: list[str],
        guard: dst.Guard,
    ) -> int:
        """Start moving the ``files`` (old paths, relative to the chosen folder) of the plan the
        preview job built. Nothing is read but the folder listing: the token (path, template,
        sanitization, every file's size and mtime) must still match, or the plan is stale."""
        stale = StalePlan(Msg("restructure.stale"))
        with self._lock:
            plan = self._plan
        if not isinstance(plan, Plan) or plan.token != token or plan.root != root or plan.template != template:
            raise stale
        inv = scan_tree(root, guard=guard)
        if inv.truncated or _token(root, template, cfg.signature(), inv) != token:
            raise stale
        unknown = [f for f in files if f not in plan.new_path]
        if unknown:
            raise RestructureError(Msg("restructure.unmovable", file=unknown[0]))
        selected = sorted(set(files))
        if not selected:
            raise RestructureError(Msg("restructure.none_selected"))
        with self._start_lock:
            if self.is_running():
                raise RestructureBusy(Msg("restructure.busy"))
            self._cancel = threading.Event()
            with self._lock:
                self._total, self._done, self._counts = len(selected), 0, Counter()
                self._folder, self._active, self._report = str(plan.root), True, None
                self._phase = "move"
                self._plan = self._view = None  # a plan is used once
            self._thread = threading.Thread(
                target=self._run, args=(plan, selected, guard, self._cancel),
                name="restructure", daemon=True,
            )
            self._thread.start()
        self.bus.publish("restructure.started", {"total": len(selected)})
        self._emit(force=True)
        return len(selected)

    def start_job(
        self, job: ProfileJob, cfg: tpl.SanitizeConfig, token: str, items: list[str], guard: dst.Guard,
    ) -> int:
        """Start the selected ``items`` (tag writes and moves) of the plan the preview job built. Every
        root is listed again: the token (every file's size and mtime, the options) must still match."""
        stale = StalePlan(Msg("restructure.stale"))
        with self._lock:
            bundle = self._plan
        if not isinstance(bundle, Bundle) or bundle.token != token:
            raise stale
        invs: dict[str, Inventory] = {}
        for name, folder, _t in job.roots():
            inv = scan_tree(folder, guard=guard)
            if inv.truncated:
                raise stale
            invs[name] = inv
        if _bundle_token(job, cfg.signature(), invs) != token:
            raise stale
        movable = bundle.movable
        selected = sorted(set(items))
        unknown = [i for i in selected if i not in movable and i not in bundle.updates]
        if unknown:
            raise RestructureError(Msg("restructure.unmovable", file=unknown[0]))
        if not selected:
            raise RestructureError(Msg("restructure.none_selected"))
        with self._start_lock:
            if self.is_running():
                raise RestructureBusy(Msg("restructure.busy"))
            self._cancel = threading.Event()
            with self._lock:
                self._total, self._done, self._counts = len(selected), 0, Counter()
                self._folder, self._active, self._report = str(job.flac_dir), True, None
                self._phase = "tags" if any(i in bundle.updates for i in selected) else "move"
                self._plan = self._view = None  # a plan is used once
            self._thread = threading.Thread(
                target=self._run_bundle, args=(bundle, selected, guard, self._cancel),
                name="restructure", daemon=True,
            )
            self._thread.start()
        self.bus.publish("restructure.started", {"total": len(selected)})
        self._emit(force=True)
        return len(selected)

    def cancel(self, wait: bool = False) -> bool:
        running = self.is_running()
        self._cancel.set()
        t = self._thread
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=15)
        return running

    shutdown = cancel

    # -------------------------------------------------------------- internals

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit > 0.15:
            self._last_emit = now
            self.bus.publish("restructure.progress", self.progress())

    def _tick(self, key: str) -> None:
        with self._lock:
            self._counts[key] += 1
            self._done += 1
        self._emit()

    def _run(self, plan: Plan, selected: list[str], guard: dst.Guard, cancel: threading.Event) -> None:
        started = datetime.now(UTC)
        report: dict[str, Any] = {}
        error: Any = None
        try:
            report = self._execute(plan, selected, guard, cancel)
        except Exception as exc:  # noqa: BLE001
            error = Msg("error.exception", type=type(exc).__name__, error=str(exc))
            report = {"totals": {}, "excluded": {}, "files": [], "removed_folders": []}
        report = {
            "folder": str(plan.root), "template": plan.template, "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(), "cancelled": cancel.is_set(), "error": error,
            **report,
        }
        moves = report.pop("_history", [])
        with contextlib.suppress(Exception):  # an informational entry never disturbs the job
            history.record_restructure(self.engine, str(plan.root), plan.template, moves, started)
        with self._lock:
            self._report = report
            self._active = False
        self._emit(force=True)
        self.bus.publish("restructure.finished", {"cancelled": report["cancelled"]})

    def _run_bundle(self, bundle: Bundle, selected: list[str], guard: dst.Guard, cancel: threading.Event) -> None:
        started = datetime.now(UTC)
        job = bundle.job
        error: Any = None
        report: dict[str, Any] = {}
        try:
            report = self._execute_bundle(bundle, selected, guard, cancel)
        except Exception as exc:  # noqa: BLE001
            error = Msg("error.exception", type=type(exc).__name__, error=str(exc))
            report = {"totals": {}, "excluded": {}, "files": [], "removed_folders": []}
        report = {
            "folder": str(job.flac_dir), "template": job.flac_template, "mode": "profile",
            "profile": job.profile_name, "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(), "cancelled": cancel.is_set(), "error": error,
            **report,
        }
        moves = report.pop("_history", [])
        with contextlib.suppress(Exception):  # an informational entry never disturbs the job
            history.record_restructure(self.engine, str(job.flac_dir), job.flac_template, moves, started)
        with self._lock:
            self._report = report
            self._active = False
        self._emit(force=True)
        self.bus.publish("restructure.finished", {"cancelled": report["cancelled"]})

    def _execute_bundle(
        self, bundle: Bundle, selected: list[str], guard: dst.Guard, cancel: threading.Event
    ) -> dict[str, Any]:
        """Tag writes first (derived files only: a FLAC is never rewritten), then the moves: the FLAC
        root, then every derived root."""
        job = bundle.job
        files: list[dict[str, Any]] = []
        totals: Counter = Counter()
        removed: list[str] = []
        history_rows: list[dict[str, Any]] = []
        excluded: Counter = Counter()
        roots = {d.name: d for d in job.derived}
        tags_batch = "tags-" + uuid.uuid4().hex
        writes = [bundle.updates[i] for i in selected if i in bundle.updates]
        with self._lock:
            self._phase = "tags" if writes else "move"
        sources: dict[str, st.FlacSource] = {}
        for u in writes:
            if cancel.is_set():
                totals["tags_not_done"] += 1
                files.append({"from": u.derived, "to": u.derived, "kind": "tags", "root": u.dest,
                              "status": "cancelled", "method": None, "error": None})
                continue
            d = roots[u.dest]
            target = d.folder / u.derived
            status, err = "written", None
            try:
                real_parent = Path(os.path.realpath(target.parent))
                if not dst.inside(Path(os.path.realpath(d.folder)), real_parent):
                    raise LocalizedOSError(Msg("restructure.dest_escapes", root=str(d.folder)))
                if (why := guard.dir_problem(real_parent)) is not None:
                    raise LocalizedOSError(why)
                if os.path.islink(target):
                    raise LocalizedOSError(Msg("restructure.changed_after_preview"))
                stat = os.lstat(target)
                if (stat.st_size, stat.st_mtime_ns) != bundle.invs[u.dest].files[u.derived]:
                    raise LocalizedOSError(Msg("restructure.changed_after_preview"))
                src = sources.get(u.flac)
                if src is None:
                    sources.clear()
                    src = sources[u.flac] = st.read_flac_source(job.flac_dir / u.flac)
                with activity.record(self.engine, self.settings, tags_batch, "tags", target, target):
                    st.write_tags(d.spec, src, target, cancel)
                if (p := bundle.plans.get(u.dest)) is not None:  # the move below expects the new size and mtime
                    ns = os.lstat(target)
                    p.inv.files[f"{d.prefix}/{u.derived}" if d.prefix else u.derived] = (ns.st_size, ns.st_mtime_ns)
                totals["tags_written"] += 1
            except Exception as exc:  # noqa: BLE001 - one file never stops the others; the original is untouched
                status = "failed"
                if isinstance(exc, LocalizedError):
                    err = error_msg(exc)
                elif isinstance(exc, OSError):
                    err = os_msg(exc)
                else:
                    err = Msg("error.exception", type=type(exc).__name__, error=str(exc))
                if cancel.is_set():
                    status = "cancelled"
                totals["tags_failed" if status == "failed" else "tags_not_done"] += 1
            files.append({"from": u.derived, "to": u.derived, "kind": "tags", "root": u.dest, "status": status,
                          "method": None, "error": err})
            self._tick("failed" if status == "failed" else "tags")
        sources.clear()
        with self._lock:
            self._phase = "move"
        order = [FLAC_ROOT, *(d.name for d in job.derived)]
        for name in order:
            plan = bundle.plans.get(name)
            if plan is None:
                continue
            rels = [r for i in selected if (m := bundle.movable.get(i)) is not None and m[0] == name for r in [m[1]]]
            if not rels:
                continue
            res = self._execute(plan, rels, guard, cancel)
            for f in res["files"]:
                f["root"] = name
            files += res["files"]
            removed += [f"{name}:{x}" for x in res["removed_folders"]]
            history_rows += res.get("_history", [])
            for k, v in res["totals"].items():
                if k != "selected":
                    totals[k] += v
        for p in bundle.plans.values():
            excluded["in_place"] += len(p.in_place)
            excluded["missing"] += len(p.missing)
            excluded["conflicts"] += len(p.conflicts)
        excluded["unreadable"] = sum(1 for fs in bundle.audio.values() for a in fs.values() if a.error)
        excluded["unmatched"] = len(bundle.pairing.unmatched)
        totals["selected"] = len(selected)
        totals["tags_uptodate"] = len(bundle.uptodate)
        base = {k: 0 for k in ("moved", "renamed", "copied", "failed", "not_done", "related_moved", "playlists_rewritten",
                               "manifests_rewritten", "checksums_rewritten", "related_skipped", "related_failed",
                               "removed_folders", "tags_written", "tags_failed", "tags_not_done")}
        totals = {**base, **totals}
        totals["removed_folders"] = len(removed)
        return {"totals": totals, "excluded": dict(excluded), "files": files, "removed_folders": sorted(removed),
                "_history": history_rows}

    def _execute(
        self, plan: Plan, selected: list[str], guard: dst.Guard, cancel: threading.Event
    ) -> dict[str, Any]:
        root = plan.root
        root_real = Path(os.path.realpath(root))
        dir_cache: dict[Path, str | None] = {}

        def dir_problem(d: Path) -> str | None:
            """Why FlacFlow must not write into ``d`` (None: fine). Symlinked folders on the way
            are resolved: the real place must stay inside the chosen folder."""
            real = Path(os.path.realpath(d))
            if real not in dir_cache:
                if not dst.inside(root_real, real):
                    dir_cache[real] = Msg("restructure.dest_escapes", root=str(root))
                else:
                    dir_cache[real] = guard.dir_problem(real)
            return dir_cache[real]

        batch = "move-" + uuid.uuid4().hex
        files: list[dict[str, Any]] = []
        moved: dict[str, str] = {}  # old rel -> new rel
        history_rows: list[dict[str, Any]] = []
        counts: Counter = Counter()
        old_dirs: set[str] = set()

        def entry(src: str, to: str, status: str, kind: str = "track", method: str | None = None,
                  err: Any = None) -> None:
            if len(files) < MAX_REPORT_FILES:
                files.append({"from": src, "to": to, "kind": kind, "status": status,
                              "method": method, "error": err})

        # ---- audio: passes until nothing more can move (a path freed by another move)
        pending = list(selected)
        while pending and not cancel.is_set():
            deferred: list[str] = []
            progress_made = False
            for old in pending:
                if cancel.is_set():
                    deferred.append(old)
                    continue
                new = plan.new_path[old]
                src, target = root / old, root / new
                if (why := dir_problem(src.parent) or dir_problem(target.parent)) is not None:
                    counts["failed"] += 1
                    entry(old, new, "failed", err=why)
                    self._tick("failed")
                    continue
                try:
                    st = os.lstat(src)
                    if (st.st_size, st.st_mtime_ns) != plan.inv.files[old]:
                        raise LocalizedOSError(Msg("restructure.changed_after_preview"))
                    with activity.record(self.engine, self.settings, batch, "move", src, target):
                        method = move_file(src, target, cancel)
                except FileExistsError:
                    deferred.append(old)
                    continue
                except Cancelled:
                    deferred.append(old)
                    continue
                except OSError as exc:
                    counts["failed"] += 1
                    entry(old, new, "failed", err=os_msg(exc))
                    self._tick("failed")
                    continue
                progress_made = True
                moved[old] = new
                old_dirs.add(posixpath.dirname(old))
                counts["moved"] += 1
                counts["copied" if method == "copy" else "renamed"] += 1
                entry(old, new, "moved", method=method)
                a = plan.audio[old]
                history_rows.append({
                    "from": str(src), "to": str(target), "size": a.size,
                    "album": T.get_first(a.tags, "ALBUM") or "",
                    "artist": T.get_first(a.tags, "ALBUMARTIST") or T.get_first(a.tags, "ARTIST") or "",
                })
                # a same-stem .lrc (synced lyrics, DESIGN 18.1) follows its track and its new name
                lrc_old, lrc_new = os.path.splitext(old)[0] + ".lrc", os.path.splitext(new)[0] + ".lrc"
                if os.path.isfile(root / lrc_old):
                    try:
                        with activity.record(self.engine, self.settings, batch, "move", root / lrc_old, root / lrc_new):
                            lrc_method = move_file(root / lrc_old, root / lrc_new, cancel)
                        counts["related_moved"] += 1
                        entry(lrc_old, lrc_new, "moved", "lrc", lrc_method)
                        history_rows.append({"from": str(root / lrc_old), "to": str(root / lrc_new),
                                             "kind": "lrc", "size": os.path.getsize(root / lrc_new)})
                    except FileExistsError:
                        counts["related_skipped"] += 1
                        entry(lrc_old, lrc_new, "skipped", "lrc", err=Msg("restructure.exists_skip"))
                    except Cancelled:
                        pass
                    except OSError as exc:
                        counts["related_failed"] += 1
                        entry(lrc_old, lrc_new, "failed", "lrc", err=os_msg(exc))
                self._tick("moved")
            pending = deferred
            if not progress_made:
                break
        for old in pending:
            new = plan.new_path[old]
            if cancel.is_set():
                counts["not_done"] += 1
                entry(old, new, "cancelled")
            else:
                counts["failed"] += 1
                entry(old, new, "failed", err=Msg("restructure.dest_exists"))
                self._tick("failed")

        # ---- related files of the albums that moved completely
        related, _ = compute_related(plan, set(moved))
        # references to the files that follow the album (cover, cue...) move with them too
        follows = {**moved, **{m.src: m.dst for m in related if m.skip is None}}
        for m in related:
            if cancel.is_set():
                break
            if m.skip is not None:
                counts["related_skipped"] += 1
                entry(m.src, m.dst, "skipped", m.kind, err=m.skip)
                continue
            src, target = root / m.src, root / m.dst
            try:
                if (why := dir_problem(src.parent) or dir_problem(target.parent)) is not None:
                    raise LocalizedOSError(why)
                if m.kind in ("playlist", "manifest", "checksum"):
                    st_src = src.lstat()
                    if src.is_symlink() or plan.inv.files[m.src] != (st_src.st_size, st_src.st_mtime_ns):
                        raise LocalizedOSError(Msg("restructure.changed_after_preview"))
                    with activity.record(self.engine, self.settings, batch, "rewrite", src, target):
                        self._move_rewritten(root, m, src, target, follows, counts)
                    entry(m.src, m.dst, "moved", m.kind, "rewrite")
                else:
                    with activity.record(self.engine, self.settings, batch, "move", src, target):
                        method = move_file(src, target, cancel)
                    counts["related_moved"] += 1
                    entry(m.src, m.dst, "moved", m.kind, method)
                old_dirs.add(posixpath.dirname(m.src))
                history_rows.append({"from": str(src), "to": str(target), "kind": m.kind,
                                     "size": os.path.getsize(target)})
            except Cancelled:
                break
            except FileExistsError:
                counts["related_skipped"] += 1
                entry(m.src, m.dst, "skipped", m.kind, err=Msg("restructure.exists_skip"))
            except OSError as exc:
                counts["related_failed"] += 1
                entry(m.src, m.dst, "failed", m.kind, err=os_msg(exc))

        # ---- folders left empty, up to the chosen folder (excluded)
        removed: list[str] = []
        for d in sorted(old_dirs, key=lambda x: -x.count("/")):
            cur = d
            while cur:
                if dir_problem(root / cur) is not None:
                    break
                try:
                    os.rmdir(root / cur)
                except OSError:
                    break
                removed.append(cur)
                cur = posixpath.dirname(cur)
        return {
            "totals": {
                "selected": len(selected),
                "moved": counts["moved"], "renamed": counts["renamed"], "copied": counts["copied"],
                "failed": counts["failed"], "not_done": counts["not_done"],
                "related_moved": counts["related_moved"],
                "playlists_rewritten": counts["playlists_rewritten"],
                "manifests_rewritten": counts["manifests_rewritten"],
                "checksums_rewritten": counts["checksums_rewritten"],
                "related_skipped": counts["related_skipped"], "related_failed": counts["related_failed"],
                "removed_folders": len(removed),
            },
            "excluded": {
                "in_place": len(plan.in_place), "missing": len(plan.missing),
                "conflicts": len(plan.conflicts), "unreadable": len(plan.unreadable),
            },
            "files": files,
            "removed_folders": sorted(removed),
            "_history": history_rows,
        }

    @staticmethod
    def _move_rewritten(
        root: Path, m: RelatedMove, src: Path, target: Path, moved: dict[str, str], counts: Counter
    ) -> None:
        """Playlist or manifest: written at the new place with the new relative paths, then the old
        one goes. An unreadable one is moved as it is."""
        old_dir, new_dir = posixpath.dirname(m.src), posixpath.dirname(m.dst)
        raw = src.read_bytes()
        try:
            if m.kind == "playlist":
                text, n = rewrite_playlist(raw.decode("utf-8"), old_dir, new_dir, moved)
                data = text.encode("utf-8")
            elif m.kind == "checksum":
                text, n = rewrite_checksum(
                    raw.decode("utf-8"), CHECKSUM_EXTS[os.path.splitext(m.src)[1].lower()], old_dir, new_dir, moved
                )
                data = text.encode("utf-8")
            else:
                data, n = rewrite_manifest(raw, old_dir, new_dir, moved)
        except (UnicodeDecodeError, ValueError, TypeError, AttributeError) as exc:
            if src == target:
                raise OSError(errno.EINVAL, os.strerror(errno.EINVAL), str(src)) from exc
            move_file(src, target, threading.Event())
            counts["related_moved"] += 1
            return
        if src == target:
            if not n:
                return
            tmp = target.with_name(f".fftmp-{uuid.uuid4().hex}")
            try:
                write_new(tmp, data)
                if src.is_symlink() or src.read_bytes() != raw:
                    raise FileExistsError(str(src))
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
        else:
            if os.path.lexists(target):
                raise FileExistsError(str(target))
            write_new(target, data)
            os.unlink(src)
        counts[{"playlist": "playlists_rewritten", "checksum": "checksums_rewritten"}.get(
            m.kind, "manifests_rewritten")] += 1
        counts["related_moved"] += 1
