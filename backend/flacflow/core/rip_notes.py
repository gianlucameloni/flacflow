"""Read-only, local claims from neighbouring files. Never evidence about audio."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from ..db.models import Workspace
from ..settings import Settings
from .cueimport import MAX_SHEET_BYTES, CueError, decode_sheet
from .paths import logical_rel

MAX_DIRS = 16
MAX_ENTRIES = 4096
MAX_FILES = 8


@dataclass
class Log:
    file: str
    tool: str
    errors: bool
    no_errors: bool
    accurate: bool
    unverified: bool


@dataclass
class Cue:
    file: str
    pre: list[int]


@dataclass
class Report:
    logs: list[Log] = field(default_factory=list)
    cues: list[Cue] = field(default_factory=list)
    partial: bool = False


def parse_log(name: str, lines: list[str]) -> Log | None:
    """Require a signature and a second format marker. Never infer success from silence."""
    if not lines:
        return None
    header = lines[0]
    opening = lines[1:12]
    if re.match(r"Exact Audio Copy V[0-9]", header) and any(
        line.startswith("EAC extraction logfile from ") for line in opening
    ):
        tool = "EAC"
    elif re.match(r"X Lossless Decoder version [0-9]", header) and any(
        line.startswith("XLD extraction logfile from ") for line in opening
    ):
        tool = "XLD"
    elif re.match(r"Log created by: whipper [0-9]", header) and "Tracks:" in lines:
        tool = "whipper"
    elif re.match(r"dBpoweramp Release [0-9].* Digital Audio Extraction Log from ", header) and any(
        re.match(r"Track [0-9]+: ", line) for line in lines
    ):
        tool = "dBpoweramp"
    else:
        return None

    statements = set(lines)
    errors = bool(statements & {"There were errors", "Copy aborted"})
    unverified = "Some tracks could not be verified as accurate" in statements
    clean = "No errors occurred" in statements
    accurate = "All tracks accurately ripped" in statements
    if tool == "whipper":
        unverified = "AccurateRip Summary: Some tracks could not be verified as accurate" in statements
        errors = bool(statements & {"Status: There were errors", "Health Status: There were errors"})
        clean = bool(statements & {"Status: No errors occurred", "Health Status: No errors occurred"})
        accurate = "AccurateRip Summary: All tracks accurately ripped" in statements
    elif tool == "dBpoweramp":
        errors = any(re.match(r"Track [0-9]+:\s+(?:Error|Failed)\b", line) for line in lines)
        clean = accurate = unverified = False
    return Log(name, tool, errors, clean and not errors, accurate and not errors and not unverified, unverified)


def pre_tracks(lines: list[str], audio: set[str], direct: bool) -> list[int]:
    """Only explicit PRE flags on indexed AUDIO tracks. Never open a FILE reference."""
    matched = pre = False
    track = 0
    result = []
    for line in lines:
        key, *rest = line.split(maxsplit=1)
        value = rest[0] if rest else ""
        if key.upper() == "FILE":
            track = 0
            ref = re.fullmatch(r'(?:"([^"]+)"|([^"\s]+))\s+(?:WAVE|FLAC)', value, re.I)
            leaf = (ref[1] or ref[2]) if ref else ""
            matched = bool(leaf) and not any(c in leaf for c in "/\\:") and (
                leaf.lower().endswith(".flac") if direct else leaf in audio
            )
        elif key.upper() == "TRACK":
            match = re.fullmatch(r"([0-9]{2})\s+AUDIO", value, re.I)
            track = int(match[1]) if match and matched else 0
            pre = False
        elif track and key.upper() == "FLAGS":
            flags = set(value.upper().split())
            pre = "PRE" in flags and flags <= {"PRE", "DCP", "4CH", "SCMS"}
        elif track and key.upper() == "INDEX" and re.fullmatch(
            r"01\s+[0-9]{2,6}:[0-5][0-9]:(?:[0-6][0-9]|7[0-4])", value
        ):
            if pre and (not direct or f"{track:02d}.flac" in audio):
                result.append(track)
            track = 0
    return sorted(set(result))


@contextmanager
def _directory(root: Path, rel: Path) -> Iterator[int | Path]:
    """Pin each component on POSIX. Reject junctions as well as symlinks on Windows."""
    if rel.anchor or ".." in rel.parts:
        raise ValueError
    if os.name == "nt":
        path = root
        for part in rel.parts:
            path /= part
            if path.is_symlink() or path.is_junction():
                raise ValueError
        yield path
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in rel.parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read(directory: int | Path, entry: os.DirEntry[str]) -> list[str]:
    info = (directory / entry.name).lstat() if isinstance(directory, Path) else entry.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SHEET_BYTES:
        raise ValueError
    if isinstance(directory, int):
        fd = os.open(entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    else:
        fd = os.open(directory / entry.name, os.O_RDONLY | os.O_BINARY)
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
            raise ValueError
        raw = stream.read(MAX_SHEET_BYTES + 1)
    if len(raw) != info.st_size or raw.count(b"\n") + raw.count(b"\r") > 65536:
        raise ValueError
    text, _ = decode_sheet(raw)
    return [s for line in text.split("\n") if (s := line.strip())]


def collect(settings: Settings, ws: Workspace, folder: str, paths: Sequence[str]) -> Report:
    report = Report()
    root = settings.source.resolve()
    prefix = Path()
    direct = ws.source_kind == "cue"
    if ws.source_kind == "zip":
        if not ws.staging_dir:
            return Report(partial=True)
        root = settings.staging_dir.resolve()
        try:
            prefix = Path(ws.staging_dir).relative_to(settings.staging_dir)
        except ValueError:
            return Report(partial=True)
        album = prefix / logical_rel(folder)
    elif direct:
        album = Path(ws.root_rel).parent
    else:
        album = Path(folder)
        allowed = ws.source_roots or [ws.root_rel]
        if not any(album.is_relative_to(Path(r)) for r in allowed):
            return Report(partial=True)

    folders: dict[Path, set[str]] = {album: set()}
    for path in paths:
        member = Path(logical_rel(path)) if ws.source_kind in {"zip", "cue"} else Path(path)
        parent = album if direct else prefix / member.parent
        if not parent.is_relative_to(album) or (parent not in folders and len(folders) >= MAX_DIRS):
            report.partial = True
            continue
        folders.setdefault(parent, set()).add(member.name)

    entries = files = 0
    sheet = Path(ws.root_rel).name if direct else None
    for parent, audio in sorted(folders.items()):
        try:
            with _directory(root, parent) as directory, os.scandir(directory) as items:
                candidates = []
                for entry in items:
                    entries += 1
                    if entries > MAX_ENTRIES:
                        report.partial = True
                        break
                    name = entry.name
                    cue = name.lower().endswith(".cue")
                    if (cue and (sheet is None or name == sheet)) or name.lower().endswith(".log"):
                        candidates.append(entry)
                # Read sheets first so unrelated logs cannot crowd out an imported CUE.
                for entry in sorted(candidates, key=lambda e: (e.name.lower().endswith(".log"), e.name)):
                    name = entry.name
                    files += 1
                    if files > MAX_FILES:
                        report.partial = True
                        return report
                    label = (parent.relative_to(album) / name).as_posix()
                    try:
                        label.encode("utf-8")
                        lines = _read(directory, entry)
                    except (OSError, ValueError, CueError):
                        report.partial = True
                        continue
                    if name.lower().endswith(".cue"):
                        if tracks := pre_tracks(lines, audio, direct):
                            report.cues.append(Cue(label, tracks))
                    elif log := parse_log(label, lines):
                        report.logs.append(log)
                if entries > MAX_ENTRIES:
                    break
        except (OSError, ValueError):
            report.partial = True
    report.cues.sort(key=lambda cue: cue.file)
    report.logs.sort(key=lambda log: log.file)
    return report
