"""Local purchase decisions. No file operation can be authorised by these records."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlmodel import Session

from ..db.models import Track, Workspace
from ..settings import Settings
from . import cueimport, sources, zipimport
from .export import profiles
from .paths import resolve_inside, split_staged_rel, to_rel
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


def issue(path: str, files: Files, saved: Records) -> tuple[str, str] | None:
    row = saved.get(path)
    if not row:
        return "unrecorded", path
    if tuple(row["stamp"]) != files[path]:
        return "changed", path
    if row.get("cue") and row["cue"] not in files:
        return "missing", row["cue"]
    return None


def coverage(files: Files, saved: Records) -> tuple[str | None, bool]:
    """Only a complete inventory can be processed. An older subset means new work."""
    if files and all(issue(path, files, saved) is None for path in files):
        return max(saved[path]["at"] for path in files), False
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
                result[to_rel(settings.source, sheet.image)] = dict(stamp=[image.st_size, image.st_mtime_ns], run=run, cue=rel)
        except (OSError, ValueError, zipimport.ZipImportError, cueimport.CueError):
            continue
    return result
