"""Local purchase decisions. No file operation can be authorised by these records."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session

from ..db.models import HistoryFile, Track, Workspace
from ..settings import Settings
from . import cueimport, history, sources, zipimport
from .export import profiles
from .export.destinations import inside_allowed_root
from .paths import resolve_inside, split_staged_rel, to_rel
from .purchase_review import Review
from .scan import SOURCE_EXTS

Files = dict[str, tuple[int, int]]
Records = dict[str, dict[str, Any]]


def key(settings: Settings) -> str:
    return "processed_sources:" + str(settings.source.resolve())


def records(session: Session, settings: Settings) -> Records:
    return profiles.get_setting(session, key(settings), {})


def remember(session: Session, settings: Settings, entries: Records, origin: str) -> None:
    if entries:
        now = datetime.now(UTC).isoformat()
        updated = {path: dict(row, at=now, origin=origin) for path, row in entries.items()}
        profiles.store_setting(session, key(settings), {**records(session, settings), **updated})


def coverage(files: Files, saved: Records) -> tuple[str | None, bool]:
    """Only a complete inventory can be processed. An older subset means new work."""
    dates = []
    for path, stamp in files.items():
        row = saved.get(path)
        if row and tuple(row["stamp"]) == stamp:
            dates.append(row["at"])
    if dates and len(dates) == len(files):
        return max(dates), False
    return None, any(path in saved for path in files)


def exported_sources(settings: Settings, ws: Workspace, tracks: list[Track],
                     runs: dict[int, int | None]) -> Records:
    """Map eligible tracks to physical originals. Staged members must cover the entire input."""
    result: Records = {}
    groups: dict[str, list[Track]] = defaultdict(list)
    for track in tracks:
        if track.id not in runs:
            continue
        staged = split_staged_rel(track.rel_path)
        if staged:
            groups[staged[0]].append(track)
        else:
            stamp = [track.size, track.mtime_ns]
            if track.staged_path:
                # The track row describes the staged conversion, not the physical original.
                try:
                    original = sources.resolve_original(settings, track.rel_path).stat()
                except (OSError, ValueError):
                    continue
                stamp = [original.st_size, original.st_mtime_ns]
            result[track.rel_path] = dict(stamp=stamp, audio=track.audio_md5, run=runs[track.id])
    for rel, members in groups.items():
        try:
            path = resolve_inside(settings.source, rel)
            st = path.stat()
            mount = ws.mounts.get(rel, {})
            if rel.lower().endswith(".zip"):
                if mount:
                    if rel in sources.mount_problems(settings, ws):
                        continue
                elif sources.zip_problem(settings, ws):
                    continue
                audio = [p for p in zipimport.member_paths(path) if p.lower().endswith(SOURCE_EXTS)]
                if sorted(t.rel_path for t in members) != sorted(f"{rel}!{p}" for p in audio):
                    continue
                result[rel] = dict(stamp=[st.st_size, st.st_mtime_ns], run=runs[members[0].id])
            else:
                sheet = cueimport.inspect_sheet(path)
                if len(members) != len(sheet.tracks):
                    continue
                image = sheet.image.stat()
                if mount and rel in sources.mount_problems(settings, ws):
                    continue
                if not mount and max(st.st_mtime, image.st_mtime) > ws.created_at.replace(tzinfo=UTC).timestamp():
                    continue
                run = runs[members[0].id]
                result[rel] = dict(stamp=[st.st_size, st.st_mtime_ns], run=run)
                result[to_rel(settings.source, sheet.image)] = dict(stamp=[image.st_size, image.st_mtime_ns], run=run)
        except (OSError, ValueError, zipimport.ZipImportError, cueimport.CueError):
            continue
    return result


def matches(session: Session, settings: Settings, files: Files, review: Review, offset: int) -> set[str]:
    """Count each source once, even with multiple historical destinations or none."""
    found: set[str] = set()
    paths = list(files)
    for start in range(0, len(paths), 500):
        review.check()
        batch = paths[start:start + 500]
        outputs: dict[str, list[HistoryFile]] = defaultdict(list)
        for old in history.previous_exports(session, batch):
            outputs[old.src_rel].append(old)
        for index, rel in enumerate(batch, offset + start):
            review.update(done=index, path=rel)
            if _matches(settings, rel, files[rel], outputs[rel], review):
                found.add(rel)
    return found


def _matches(settings: Settings, rel: str, stamp: tuple[int, int], outputs: list[HistoryFile], review: Review) -> bool:
    """A path or file size alone cannot identify a previous export."""
    for old in outputs:
        review.check()
        if old.status != "verified" or not old.sha256 or not old.src_md5:
            continue
        if not rel.lower().endswith(".flac") or old.src_size != stamp[0]:
            continue
        try:
            src = resolve_inside(settings.source, rel)
            base = Path(old.base_path)
            dest = resolve_inside(base, Path(old.dest_path).relative_to(base).as_posix())
            if (not inside_allowed_root(settings, dest) or dest.is_relative_to(settings.source.resolve())
                    or not dest.is_file() or not src.is_file()):
                continue
            stat = src.stat()
            if (stat.st_size, stat.st_mtime_ns) != stamp or stat.st_mtime_ns > old.mtime_ns:
                continue
            if (dest.stat().st_size == old.size and history.streaminfo_md5(src) == old.src_md5
                    and history.file_sha256(dest, check=review.check) == old.sha256):
                return True
        except (OSError, ValueError, RuntimeError):
            continue
    return False
