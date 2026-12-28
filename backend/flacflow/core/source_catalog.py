"""Lightweight catalog of albums, ZIPs and CUE sheets in ``FLACFLOW_SOURCE``.

Reads tags from a sample track and probes additional M4A headers for mixed albums. It
caches results in SQLite keyed by folder signature (mtime, size, track count, sample path).
ZIPs are inspected through their central directory only; CUE sheets are parsed as text.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, col, select

from ..db.models import SourceAlbumCache, Workspace
from ..i18n import Msg
from ..settings import Settings
from . import cueimport, general, lossy, zipimport
from . import tags as T
from .convert import _id3_to_tags
from .export.lossy_encoder import atoms_to_tags
from .paths import UnsafePathError, resolve_inside, to_rel
from .purchase_review import Review
from .purchases import PurchaseWatcher, get_interval, inbox_entry
from .scan import COVER_EXTS, LOSSY_EXTS, ScannedAlbum, _listdir, is_alac, scan_tree

_YEAR_RE = re.compile(r"\b(1\d{3}|2\d{3})\b")
_THUMB_MAX = 160
_THUMB_CACHE_MAX = 256
_thumb_cache: OrderedDict[tuple[str, int, int], bytes] = OrderedDict()


def _format_rate(rate: int) -> str:
    if not rate:
        return ""
    khz = rate / 1000
    return f"{int(khz)}" if khz.is_integer() else f"{khz:.1f}"


def _pcm_label(fmt: str, bit_depth: int, sample_rate: int) -> str:
    rate_s = _format_rate(sample_rate)
    if bit_depth and rate_s:
        return f"{fmt} {bit_depth}/{rate_s}"
    if rate_s:
        return f"{fmt} {rate_s} kHz"
    return fmt


def _extract_year(raw: str | None) -> int | None:
    if not raw:
        return None
    m = _YEAR_RE.search(raw)
    return int(m.group(1)) if m else None


def _folder_fallback(folder_rel: str) -> tuple[str, str]:
    parts = [p for p in folder_rel.split("/") if p]
    if not parts:
        return "", ""
    leaf = parts[-1]
    if " - " in leaf:
        left, right = leaf.split(" - ", 1)
        if left.strip() and right.strip():
            return left.strip(), right.strip()
    parent = parts[-2] if len(parts) >= 2 else ""
    return parent, leaf


def _read_sample_header(path: Path) -> dict[str, Any]:
    """Read lightweight tags and stream info from a single audio file (header-only)."""
    ext = path.suffix.lower()
    tags: T.Tags = {}
    source_kind = "lossless"
    codec = ext.lstrip(".")
    sample_rate = 0
    bit_depth = 0
    bitrate: int | None = None
    hi_res = False
    format_label = ext.lstrip(".").upper()
    format_rank = 2000

    try:
        if ext == ".flac":
            from mutagen.flac import FLAC

            audio = FLAC(path)
            if audio.tags:
                tags = T.merge_duplicate_keys(list(audio.tags))
            sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
            bit_depth = int(getattr(audio.info, "bits_per_sample", 0) or 0)
            hi_res = bit_depth >= 24 or sample_rate > 48000
            format_label = _pcm_label("FLAC", bit_depth, sample_rate)
            format_rank = (3000 if hi_res else 2000) + bit_depth * 10 + min(sample_rate // 1000, 999)
        elif ext == ".mp3":
            from mutagen.mp3 import MP3

            audio = MP3(path)
            tags, _ = _id3_to_tags(audio.tags)
            lp = lossy._mp3_probe(path)
            source_kind = "lossy"
            codec = "mp3"
            sample_rate = lp.sample_rate
            bitrate = lp.bitrate
            format_label = lp.label
            format_rank = 1000 + min(bitrate or 0, 999)
        elif ext == ".m4a":
            from mutagen.mp4 import MP4

            audio = MP4(path)
            tags = atoms_to_tags(audio.tags) if audio.tags else {}
            c = str(getattr(audio.info, "codec", "") or "").lower()
            sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
            bit_depth = int(getattr(audio.info, "bits_per_sample", 0) or 0)
            br = round((getattr(audio.info, "bitrate", 0) or 0) / 1000) or None
            if c.startswith("alac"):
                source_kind = "lossless"
                codec = "alac"
                hi_res = bit_depth >= 24 or sample_rate > 48000
                format_label = _pcm_label("ALAC", bit_depth, sample_rate)
                format_rank = (3000 if hi_res else 2000) + bit_depth * 10 + min(sample_rate // 1000, 999)
            else:
                source_kind = "lossy"
                codec = "aac"
                bitrate = br
                format_label = lossy.format_label("aac", bitrate)
                format_rank = 1000 + min(bitrate or 0, 999)
        elif ext in (".opus", ".ogg"):
            import mutagen

            audio = mutagen.File(path)
            if audio is not None:
                if audio.tags:
                    tags = T.merge_duplicate_keys(list(audio.tags))
                name = type(audio).__name__.lower()
                is_opus = "opus" in name or ext == ".opus"
                source_kind = "lossy"
                codec = "opus" if is_opus else "vorbis"
                sample_rate = int(getattr(audio.info, "sample_rate", 0) or (48000 if is_opus else 0))
                raw_br = getattr(audio.info, "bitrate", 0) or 0
                bitrate = round(raw_br / 1000) if raw_br else None
                format_label = lossy.format_label(codec, bitrate)
                format_rank = 1000 + min(bitrate or 0, 999)
        elif ext in (".aiff", ".aif"):
            from mutagen.aiff import AIFF

            audio = AIFF(path)
            tags, _ = _id3_to_tags(audio.tags)
            sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
            bit_depth = int(getattr(audio.info, "bits_per_sample", 0) or 0)
            hi_res = bit_depth >= 24 or sample_rate > 48000
            format_label = _pcm_label("AIFF", bit_depth, sample_rate)
            format_rank = (3000 if hi_res else 2000) + bit_depth * 10 + min(sample_rate // 1000, 999)
        elif ext == ".wav":
            from mutagen.wave import WAVE

            audio = WAVE(path)
            tags, _ = _id3_to_tags(audio.tags)
            sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
            bit_depth = int(getattr(audio.info, "bits_per_sample", 0) or 0)
            hi_res = bit_depth >= 24 or sample_rate > 48000
            format_label = _pcm_label("WAV", bit_depth, sample_rate)
            format_rank = (3000 if hi_res else 2000) + bit_depth * 10 + min(sample_rate // 1000, 999)
        elif ext == ".dsf":
            from mutagen.dsf import DSF

            audio = DSF(path)
            tags, _ = _id3_to_tags(audio.tags)
            sample_rate = int(getattr(audio.info, "sample_rate", 0) or 0)
            mult = round(sample_rate / 44100) if sample_rate else 64
            hi_res = True
            codec = "dsd"
            format_label = f"DSD{mult}" if mult in (64, 128, 256, 512, 1024) else "DSD"
            format_rank = 4000 + mult
        elif ext == ".dff":
            hi_res = True
            codec = "dsd"
            format_label = "DSD"
            format_rank = 4064
    except Exception:  # noqa: BLE001 - unreadable/corrupt file falls back to extension/folder info
        pass

    aa = T.artist_credit(T.get_values(tags, "ALBUMARTIST"))
    art = T.artist_credit(T.get_values(tags, "ARTIST"))
    tag_artist = aa or art
    tag_artist_sort = T.get_first(tags, "ALBUMARTISTSORT") or T.get_first(tags, "ARTISTSORT") or ""
    tag_album = (T.get_first(tags, "ALBUM") or "").strip()
    raw_date = (
        T.get_first(tags, "ORIGINALDATE")
        or T.get_first(tags, "DATE")
        or T.get_first(tags, "YEAR")
        or ""
    ).strip()
    year = _extract_year(raw_date) or _extract_year(T.get_first(tags, "DATE"))
    genres = list(dict.fromkeys(g.strip() for g in T.get_values(tags, "GENRE") if g.strip()))

    return {
        "tag_artist": tag_artist,
        "tag_artist_sort": tag_artist_sort.strip(),
        "tag_album": tag_album,
        "date": raw_date,
        "year": year,
        "genres": genres,
        "source_kind": source_kind,
        "codec": codec,
        "sample_rate": sample_rate,
        "bit_depth": bit_depth,
        "bitrate": bitrate,
        "hi_res": hi_res,
        "format_label": format_label,
        "format_rank": format_rank,
    }


def _album_kind(sample_kind: str, tracks: list[Path]) -> str:
    for path in tracks[1:]:
        ext = path.suffix.lower()
        lossy_track = ext in LOSSY_EXTS or (ext == ".m4a" and not is_alac(path))
        if lossy_track != (sample_kind == "lossy"):
            return "mixed"
    return sample_kind


Listing = tuple[list[Path], list[Path]]
Inventory = tuple[list[dict[str, Any]], list[dict[str, Any]]]
ZipCache = dict[Path, tuple[tuple[int, int, str], dict[str, Any]]]


class SourceCatalog:
    """One per app. Share overlapping scans, never a request's workspace or inbox state."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: Future[Inventory] | None = None
        self._refreshing = False
        self._incremental = False
        self._zips: ZipCache = {}
        self._directories: dict[Path, tuple[tuple[int, int, int], Listing]] = {}
        self._last: Inventory | None = None
        self._partial: Inventory | None = None
        self._verified = 0.0
        self._rules: tuple[str, tuple[str, ...]] | None = None

    @staticmethod
    def _path(settings: Settings) -> Path:
        return settings.config / "cache" / "source-catalog-v1.json"

    def snapshot(self, settings: Settings) -> Inventory:
        """For display only. Never use a snapshot to open a file or decide an export."""
        with self._lock:
            current, partial = self._last, self._partial
        if current is not None:
            return current
        try:
            data = json.loads(self._path(settings).read_text(encoding="utf-8"))
            if data["source"] == str(settings.source):
                albums, items = data["albums"], data["standalone"]
                if all(isinstance(item["path"], str) for item in albums + items):
                    return albums, items
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return partial or ([], [])

    def _save(self, settings: Settings, result: Inventory) -> None:
        path = self._path(settings)
        tmp = path.with_suffix(".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {"source": str(settings.source), "albums": result[0], "standalone": result[1]}
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Could not save the source catalog preview", exc_info=True)

    def inventory(
        self, session: Session, settings: Settings, refresh: bool, incremental: bool = False, task: Review | None = None,
    ) -> Inventory:
        while True:
            with self._lock:
                pending = self._pending
                if pending is None:
                    self._pending = current = Future()
                    self._refreshing = refresh
                    self._incremental = incremental
                    break
                retry = (refresh and not self._refreshing) or (not incremental and self._incremental)
            result = pending.result()
            if not retry:
                return result
            # A manual refresh must bypass listings reused by a periodic scan.
        try:
            result = self._scan(session, settings, refresh, incremental, task)
            if result != self._last:
                self._save(settings, result)
        except BaseException as exc:
            with self._lock:
                self._pending = None
                self._partial = None
                self._verified = 0.0
                current.set_exception(exc)
            raise
        with self._lock:
            self._pending = None
            self._last, self._partial = result, None
            current.set_result(result)
        return result

    def _scan(self, session: Session, settings: Settings, refresh: bool, incremental: bool,
              task: Review | None) -> Inventory:
        root = settings.source.resolve()
        disc_regex = general.get_disc_regex(session, settings)
        cover_names = general.get_cover_names(session)
        # Directory timestamps reveal membership changes, but not in-place tag edits.
        # Audit tracks on first use, every 15 minutes, and on every explicit refresh.
        rules = (disc_regex, tuple(cover_names))
        quick = (
            incremental and not refresh and self._last is not None and rules == self._rules
            and self._verified > 0 and time.monotonic() - self._verified < 900
        )
        unchanged: set[Path] = set()
        # Share listings across disc detection, recursion and ZIP/CUE discovery, including
        # files below disc folders that the album scanner deliberately skips.
        previous, self._directories = self._directories, {}
        listings: dict[Path, Listing] = {}
        standalone: list[Path] = []
        todo = [root]
        visited: set[Path] = set()
        while todo:
            if task:
                task.update(phase="folders", done=len(visited))
            folder = todo.pop()
            try:
                real = folder.resolve()
                if real in visited or not real.is_relative_to(root):
                    continue
                visited.add(real)
                stat = folder.stat()
            except OSError:
                continue
            key = (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns)
            cached = previous.get(folder)
            if not refresh and cached and cached[0] == key:
                listing = cached[1]
                unchanged.add(folder)
            else:
                listing = _listdir(folder)
            listings[folder] = listing
            dirs, files = listing
            self._directories[folder] = (key, listing)
            todo.extend(reversed(dirs))
            standalone.extend(f for f in files if f.suffix.lower() in (".zip", ".cue"))

        if quick and self._last is not None and unchanged == previous.keys() == listings.keys():
            return self._last

        if task:
            task.update(phase="catalog", done=0)
        scanned = scan_tree(
            root, disc_regex, cover_names=cover_names, listdir=lambda p: listings.get(p, ([], []))
        )
        self._zips = {} if refresh else {p: self._zips[p] for p in standalone if p in self._zips}
        items, images = _collect_standalone(
            root, re.compile(disc_regex, re.IGNORECASE), standalone, self._zips
        )

        def publish(rows: list[dict[str, Any]]) -> None:
            with self._lock:
                self._partial = (rows.copy(), items)

        reusable = {a["path"]: a for a in self._last[0]} if quick and self._last else {}
        albums = _albums(session, root, scanned, images, publish, reusable, unchanged, task)
        if task:
            task.update(phase="albums", done=len(scanned), total=len(scanned))
        if not quick:
            self._verified = time.monotonic()
        self._rules = rules
        return albums, items


def _collect_standalone(
    root: Path, disc_re: re.Pattern[str], paths: list[Path], zips: ZipCache
) -> tuple[list[dict[str, Any]], set[tuple[str, str]]]:
    """Collect standalone items and single-image FLACs already represented by a CUE."""
    standalone: list[dict[str, Any]] = []
    cue_images: set[tuple[str, str]] = set()
    for p in paths:
        name = p.name
        try:
            rel = to_rel(root, p)
            st = p.stat()
        except (ValueError, OSError):
            continue
        parent_rel = rel.rpartition("/")[0]
        kind = p.suffix.lower()[1:]
        item: dict[str, Any] = {
            "kind": kind,
            "path": rel,
            "name": name,
            "parent_rel": parent_rel,
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "modified_at": datetime.fromtimestamp(st.st_mtime_ns / 1e9, UTC).isoformat(),
            "track_count": 0,
            "capped": False,
            "artist": "",
            "album": name[:-4],
            "year": None,
            "error": None,
        }
        if kind == "zip":
            key = (st.st_size, st.st_mtime_ns, disc_re.pattern)
            cached = zips.get(p)
            if cached and cached[0] == key:
                standalone.append(cached[1])
                continue
            try:
                info = zipimport.browse_info(p, disc_re)
                item["track_count"] = int(info["flac_count"])  # type: ignore[arg-type]
                item["capped"] = bool(info["capped"])
                item["size"] = max(st.st_size, int(info["size"]))  # type: ignore[arg-type]
                zips[p] = (key, item)
            except zipimport.ZipImportError as exc:
                item["error"] = exc.msg if hasattr(exc, "msg") else str(exc)
        else:
            # Even an unchanged CUE may now reference a different or missing image.
            try:
                sheet = cueimport.inspect_sheet(p)
                item["track_count"] = len(sheet.tracks)
                item["artist"] = (sheet.performer or "").strip()
                item["album"] = (sheet.title or name[:-4]).strip()
                item["year"] = _extract_year(sheet.metadata.get("DATE"))
                with contextlib.suppress(OSError):
                    item["size"] = sheet.image.stat().st_size
                cue_images.add((parent_rel, sheet.image.name))
            except cueimport.CueError as exc:
                item["error"] = exc.msg if hasattr(exc, "msg") else str(exc)
        standalone.append(item)
    return standalone, cue_images


def _covered_by_workspace(ws: Workspace | None, rel: str) -> bool:
    if ws is None:
        return False
    roots = ws.source_roots or ([ws.root_rel] if ws.root_rel != "" else [""])
    return any(r == "" or rel == r or rel.startswith(r + "/") for r in roots)


def _resolve_state(
    rel: str,
    states: dict[str, Any],
    watcher: PurchaseWatcher,
) -> tuple[str, Any, dict[str, Any] | None]:
    """Resolve inbox state, reason and automatic status for ``rel`` or its ancestor purchase."""
    prefixes: list[str] = [rel]
    cur = rel
    while "/" in cur:
        cur = cur.rsplit("/", 1)[0]
        prefixes.append(cur)

    saved = inbox_entry(states, rel)
    state = saved.get("state", "inbox")
    reason = saved.get("reason")
    auto: dict[str, Any] | None = None
    if watcher.auto_state is not None:
        for p in prefixes:
            a = watcher.auto_state(p)
            if a is not None:
                auto = a
                break
    return state, reason, auto


def _album_stats(sa: ScannedAlbum, root: Path) -> tuple[int, int, int, int, str]:
    """Return ``(total_size, latest_mtime_ns, track_count, disc_count, sample_rel)``."""
    total_size = 0
    latest_mtime = 0
    with contextlib.suppress(OSError):
        latest_mtime = max(latest_mtime, sa.folder.stat().st_mtime_ns)
    discs: set[int | str] = set()
    for st in sa.tracks:
        if st.disc_folder:
            discs.add(st.suggested_disc if st.suggested_disc is not None else st.disc_folder)
        try:
            stat = st.path.stat()
            total_size += stat.st_size
            latest_mtime = max(latest_mtime, stat.st_mtime_ns)
        except OSError:
            continue
    sample_rel = to_rel(root, sa.tracks[0].path) if sa.tracks else ""
    return total_size, latest_mtime, len(sa.tracks), max(1, len(discs)), sample_rel


def _albums(
    session: Session, root: Path, scanned: list[ScannedAlbum], cue_images: set[tuple[str, str]],
    publish: Callable[[list[dict[str, Any]]], None],
    reusable: dict[str, dict[str, Any]], unchanged: set[Path], task: Review | None = None,
) -> list[dict[str, Any]]:
    # Load existing cache in one query
    cached_rows = {row.folder_rel: row for row in session.exec(select(SourceAlbumCache)).all()}
    alive_folders: set[str] = set()
    updates = []

    albums_out: list[dict[str, Any]] = []

    next_publish = time.monotonic()
    for index, sa in enumerate(scanned):
        if task:
            task.update(phase="albums", done=index, total=len(scanned))
        if albums_out and time.monotonic() >= next_publish:
            publish(albums_out)
            next_publish = time.monotonic() + 0.4
        if not sa.tracks:
            continue
        folder_rel = to_rel(root, sa.folder)
        # Skip single-image FLAC folder that belongs to a valid CUE sheet in the same folder
        if len(sa.tracks) == 1 and (folder_rel, sa.tracks[0].path.name) in cue_images:
            continue
        alive_folders.add(folder_rel)

        old = reusable.get(folder_rel)
        if (
            old and sa.folder in unchanged and len(sa.tracks) == old["track_count"]
            and all(t.path.parent in unchanged for t in sa.tracks)
        ):
            albums_out.append(old)
            continue
        total_size, latest_mtime, track_count, disc_count, sample_rel = _album_stats(sa, root)
        row = cached_rows.get(folder_rel)
        if (
            row is not None
            and row.meta.get("version") == 2
            and row.sig_mtime_ns == latest_mtime
            and row.sig_size == total_size
            and row.sig_count == track_count
            and row.sample_rel == sample_rel
        ):
            meta = dict(row.meta)
        else:
            meta = _read_sample_header(sa.tracks[0].path)
            meta["source_kind"] = _album_kind(meta["source_kind"], [t.path for t in sa.tracks])
            if meta["source_kind"] == "mixed":
                meta["format_rank"] = 1500
                meta["hi_res"] = False
            meta["version"] = 2
            updates.append({
                "folder_rel": folder_rel,
                "sig_mtime_ns": latest_mtime,
                "sig_size": total_size,
                "sig_count": track_count,
                "sample_rel": sample_rel,
                "meta": meta,
            })

        fb_artist, fb_album = _folder_fallback(folder_rel)
        tag_artist = str(meta.get("tag_artist") or "").strip()
        tag_album = str(meta.get("tag_album") or "").strip()
        artist = tag_artist or fb_artist
        artist_sort = str(meta.get("tag_artist_sort") or "").strip() or artist
        album = tag_album or fb_album or (sa.folder.name if folder_rel else (root.name or "source"))
        from_tags = bool(tag_artist or tag_album)
        genres = [str(g) for g in (meta.get("genres") or []) if g]

        parts = [p for p in folder_rel.split("/") if p]
        store = parts[0] if len(parts) >= 2 else ""
        parent_rel = "/".join(parts[:-1]) if len(parts) >= 2 else ""
        cover_rel = None
        if sa.cover_file is not None:
            with contextlib.suppress(ValueError, OSError):
                cover_rel = to_rel(root, sa.cover_file)

        albums_out.append(
            {
                "path": folder_rel,
                "name": sa.folder.name if folder_rel else (root.name or "source"),
                "parent_rel": parent_rel,
                "store": store,
                "artist": artist,
                "artist_sort": artist_sort,
                "album": album,
                "date": str(meta.get("date") or ""),
                "year": meta.get("year"),
                "genres": genres,
                "from_tags": from_tags,
                "track_count": track_count,
                "disc_count": disc_count,
                "size": total_size,
                "mtime_ns": latest_mtime,
                "modified_at": (
                    datetime.fromtimestamp(latest_mtime / 1e9, UTC).isoformat() if latest_mtime else None
                ),
                "source_kind": str(meta.get("source_kind") or "lossless"),
                "hi_res": bool(meta.get("hi_res")),
                "format_label": str(meta.get("format_label") or ""),
                "format_rank": int(meta.get("format_rank") or 0),
                "sample_rate": int(meta.get("sample_rate") or 0),
                "bit_depth": int(meta.get("bit_depth") or 0),
                "bitrate": meta.get("bitrate"),
                "codec": str(meta.get("codec") or ""),
                "cover_rel": cover_rel,
            }
        )

    stale = cached_rows.keys() - alive_folders
    for folder_rel in stale:
        session.delete(cached_rows[folder_rel])
    if updates:
        stmt = insert(SourceAlbumCache.__table__)
        session.execute(stmt.on_conflict_do_update(
            index_elements=["folder_rel"],
            set_={c.name: c for c in stmt.excluded if c.name != "folder_rel"},
        ), updates)
    if stale or updates:
        session.commit()
    return albums_out


def build_catalog(
    session: Session,
    settings: Settings,
    watcher: PurchaseWatcher,
    catalog: SourceCatalog,
    refresh: bool = False,
    preview: bool = False,
    incremental: bool = False,
    task: Review | None = None,
) -> dict[str, Any]:
    """Build the complete lightweight source catalog for the workspace picker."""
    source = settings.source
    interval_min = get_interval(session)
    last_check = (
        datetime.fromtimestamp(watcher.last_check, UTC).isoformat()
        if watcher.last_check
        else None
    )
    if not source.is_dir():
        return {
            "albums": [],
            "standalone": [],
            "genres": [],
            "last_check": last_check,
            "interval_min": interval_min,
            "error": Msg("purchases.no_source"),
        }

    # Never present a speculative Inbox state while the first inventory is still loading.
    if not preview:
        watcher.restore(session)
    albums, standalone = (
        catalog.snapshot(settings) if preview and not refresh
        else catalog.inventory(session, settings, refresh, incremental, task)
    )
    states, pending = watcher.preview_decisions(session) if preview else (watcher.decisions(session), set())
    ws = session.exec(
        select(Workspace).where(col(Workspace.automatic).is_(False)).order_by(col(Workspace.id))
    ).first()

    def visible(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for item in items:
            rel = item["path"]
            if _covered_by_workspace(ws, rel) or (rel in pending and not inbox_entry(states, rel)):
                continue
            state, reason, auto = _resolve_state(rel, states, watcher)
            out.append({**item, "state": state, "reason": reason, "auto": auto})
        return out

    albums_out = visible(albums)
    return {
        "albums": albums_out,
        "standalone": visible(standalone),
        "genres": sorted({g for a in albums_out for g in a["genres"]}, key=str.casefold),
        "last_check": last_check,
        "interval_min": interval_min,
        "error": watcher.last_error,
    }


def cover_thumbnail(settings: Settings, rel: str) -> bytes:
    """Safely read and resize a folder cover image inside ``settings.source``."""
    target = resolve_inside(settings.source, rel)
    if target.name.startswith(".") or target.suffix.lower() not in COVER_EXTS or not target.is_file():
        raise UnsafePathError(Msg("cover.not_image"))
    st = target.stat()
    key = (str(target), st.st_size, st.st_mtime_ns)
    cached = _thumb_cache.get(key)
    if cached is not None:
        _thumb_cache.move_to_end(key)
        return cached
    with Image.open(target) as img:
        im = img.convert("RGB")
        im.thumbnail((_THUMB_MAX, _THUMB_MAX), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        data = buf.getvalue()
    _thumb_cache[key] = data
    if len(_thumb_cache) > _THUMB_CACHE_MAX:
        _thumb_cache.popitem(last=False)
    return data
