"""Local purchase decisions. No file operation can be authorised by these records."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session

from ..db.models import Track, Workspace
from ..settings import Settings
from . import cueimport, history, sources, zipimport
from .export import profiles
from .paths import resolve_inside, split_staged_rel, to_rel
from .scan import SOURCE_EXTS

Files = dict[str, tuple[int, int]]
Records = dict[str, dict[str, Any]]


def key(settings: Settings) -> str:
    return "processed_sources:" + str(settings.source.resolve())


def preview_key(settings: Settings) -> str:
    return "processed_preview:" + str(settings.source.resolve())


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


def digest(root: Path, rel: str, stamp: tuple[int, int], check: Callable[[], None] | None = None) -> str:
    """Hash only a stable physical source inside the configured tree."""
    path = resolve_inside(root, rel)
    before = path.stat()
    if path != root / rel or (before.st_size, before.st_mtime_ns) != stamp or not path.is_file():
        raise OSError("source changed")
    result = history.file_sha256(path, check=check)
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_ctime_ns, before.st_size, before.st_mtime_ns) != (
        after.st_dev, after.st_ino, after.st_ctime_ns, after.st_size, after.st_mtime_ns
    ):
        raise OSError("source changed")
    return result


def reconcile(root: Path, files: Files, saved: Records, *, baseline: bool) -> Records:
    """Return only exact matches. Older stamps can gain a baseline on a manual check."""
    updates = {}
    for rel, stamp in files.items():
        row = saved.get(rel)
        if not row or row["stamp"][0] != stamp[0]:
            continue
        same = tuple(row["stamp"]) == stamp
        expected = row.get("sha256")
        if (same and (expected or not baseline)) or (not same and not expected):
            continue
        sha = digest(root, rel, stamp)
        if same or sha == expected:
            updates[rel] = dict(row, stamp=list(stamp), sha256=sha)
    return updates


def exported_sources(settings: Settings, ws: Workspace, tracks: list[Track],
                     runs: dict[int, int | None], digests: dict[int, str]) -> Records:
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
            sha = (track.conversion or {}).get("original_sha256") if track.staged_path else digests.get(track.id)
            result[track.rel_path] = dict(stamp=stamp, audio=track.audio_md5, run=runs[track.id], sha256=sha)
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
                result[rel] = dict(stamp=[st.st_size, st.st_mtime_ns], run=runs[members[0].id],
                                   sha256=mount.get("sha") if mount else ws.zip_sha256)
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
