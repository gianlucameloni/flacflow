"""Recursive scan + grouping of FLAC files into albums/discs (DESIGN 3.2)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .paths import is_inside

COVER_NAMES = ("cover", "folder", "front", "albumart", "album")
COVER_EXTS = (".jpg", ".jpeg", ".png")
# sources other than FLAC that are converted to FLAC on load (DESIGN 17.2); ``.m4a`` is converted when it holds
# ALAC and loaded as it is when it holds AAC (lossy)
CONVERT_EXTS = (".wav", ".aiff", ".aif", ".dsf", ".dff", ".m4a")
# lossy sources loaded as they are, never converted nor re-encoded (DESIGN 18.15); AAC lives in ``.m4a``
LOSSY_EXTS = (".mp3", ".opus", ".ogg")
SOURCE_EXTS = (".flac", *CONVERT_EXTS, *LOSSY_EXTS)


def is_alac(path: Path) -> bool:
    """True for an ``.m4a`` whose audio codec is ALAC (cheap: only the headers are read)."""
    try:
        from mutagen.mp4 import MP4

        return str(MP4(path).info.codec).lower().startswith("alac")
    except Exception:  # noqa: BLE001 - unreadable: not a source we can count
        return False


def is_m4a_source(path: Path) -> bool:
    """An ``.m4a`` the workspace accepts: ALAC (converted) or AAC (loaded as it is)."""
    try:
        from mutagen.mp4 import MP4

        codec = str(MP4(path).info.codec).lower()
    except Exception:  # noqa: BLE001 - unreadable: not a source we can count
        return False
    return codec.startswith(("alac", "mp4a", "aac"))


def is_source_file(path: Path) -> bool:
    """A file a workspace accepts: FLAC, WAV, AIFF, DSD, ALAC / AAC ``.m4a``, MP3, Opus or Ogg."""
    ext = path.suffix.lower()
    if path.name.startswith(".") or ext not in SOURCE_EXTS:
        return False
    return ext != ".m4a" or is_m4a_source(path)


@dataclass
class ScannedTrack:
    path: Path
    disc_folder: str | None = None
    suggested_disc: int | None = None


@dataclass
class ScannedAlbum:
    folder: Path
    tracks: list[ScannedTrack] = field(default_factory=list)
    cover_file: Path | None = None


def natural_key(s: str) -> list[object]:
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", s)]


def disc_number(name: str, disc_re: re.Pattern[str]) -> int | None:
    m = disc_re.match(name.strip())
    if not m:
        return None
    try:
        return int(m.group("disc"))
    except (IndexError, ValueError):
        return None


def _listdir(path: Path) -> tuple[list[Path], list[Path]]:
    dirs: list[Path] = []
    files: list[Path] = []
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.name.startswith("."):
                    continue
                p = Path(e.path)
                try:
                    if e.is_dir(follow_symlinks=True):
                        dirs.append(p)
                    elif e.is_file(follow_symlinks=True):
                        files.append(p)
                except OSError:
                    continue
    except OSError:
        pass
    dirs.sort(key=lambda p: natural_key(p.name))
    files.sort(key=lambda p: natural_key(p.name))
    return dirs, files


def find_cover_file(
    folder: Path, files: list[Path], names: Sequence[str] = COVER_NAMES
) -> Path | None:
    candidates = [f for f in files if f.suffix.lower() in COVER_EXTS]
    for name in names:
        for f in candidates:
            if f.stem.casefold() == name:
                return f
    return None


def scan_tree(
    root: Path,
    disc_regex: str,
    on_progress: Callable[[int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    cover_names: Sequence[str] = COVER_NAMES,
    listdir: Callable[[Path], tuple[list[Path], list[Path]]] = _listdir,
) -> list[ScannedAlbum]:
    """Scan ``root`` and group audio sources (FLAC and the other accepted formats) into albums.

    * A folder directly containing source files is an album (lossless and lossy files in one folder stay one
      album, flagged as mixed: DESIGN 18.15).
    * A folder whose audio-containing subfolders are *all* disc-like (``CD1``, ``Disc 2``...)
      is one album, the subfolders being its discs.
    Symlinks escaping ``root`` are ignored. Hidden entries (``.foo``, ``._foo.flac``) are skipped.
    """
    disc_re = re.compile(disc_regex, re.IGNORECASE)
    root = root.resolve()
    albums: list[ScannedAlbum] = []
    found = 0
    visited: set[Path] = set()

    def flacs_in(files: list[Path]) -> list[Path]:
        # (``.m4a`` is accepted here and judged when the file is read: ALAC is converted, AAC loaded as it is)
        return [f for f in files if f.suffix.lower() in SOURCE_EXTS and is_inside(root, f)]

    def walk(folder: Path, checked: list[Path] | None = None) -> None:
        nonlocal found
        if cancelled and cancelled():
            return
        real = folder.resolve()
        if real in visited or not is_inside(root, real):
            return
        visited.add(real)
        dirs, files = listdir(folder)
        # The parent has already checked each child for disc grouping, including path safety.
        direct = checked if checked is not None else flacs_in(files)
        # direct audio-containing subfolders (one level) decide disc grouping
        sub_info: list[tuple[Path, list[Path], Path | None]] = []
        for d in dirs:
            if not is_inside(root, d):
                continue
            sd, sf = listdir(d)
            fl = flacs_in(sf)
            if fl:
                sub_info.append((d, fl, find_cover_file(d, sf, cover_names)))
        disc_subs = [
            (d, fl, c) for d, fl, c in sub_info if disc_number(d.name, disc_re) is not None
        ]
        is_multi_disc = bool(sub_info) and len(disc_subs) == len(sub_info)

        if is_multi_disc:
            album = ScannedAlbum(folder=folder)
            album.cover_file = find_cover_file(folder, files, cover_names)
            for f in direct:
                album.tracks.append(ScannedTrack(path=f))
            for d, fl, c in disc_subs:
                num = disc_number(d.name, disc_re)
                for f in fl:
                    album.tracks.append(
                        ScannedTrack(path=f, disc_folder=d.name, suggested_disc=num)
                    )
                album.cover_file = album.cover_file or c
                visited.add(d.resolve())
            albums.append(album)
            found += len(album.tracks)
            if on_progress:
                on_progress(found)
            # disc folders may contain further nested albums only if they were not disc-like;
            # here all audio subfolders are discs, so recurse only into non-audio subfolders
            disc_set = {d.resolve() for d, _, _ in disc_subs}
            for d in dirs:
                if d.resolve() not in disc_set:
                    walk(d)
            return

        if direct:
            album = ScannedAlbum(folder=folder, cover_file=find_cover_file(folder, files, cover_names))
            album.tracks = [ScannedTrack(path=f) for f in direct]
            albums.append(album)
            found += len(direct)
            if on_progress:
                on_progress(found)
        checked_children = {d: audio for d, audio, _ in sub_info}
        for d in dirs:
            walk(d, checked_children.get(d))

    walk(root)
    albums.sort(key=lambda a: natural_key(a.folder.relative_to(root).as_posix()))
    return albums


def counts_as_source(dirpath: str, name: str) -> bool:
    """Cheap name test for the folder browser and the purchases poller (ALAC / AAC checked in the file)."""
    if name.startswith("."):
        return False
    low = name.lower()
    if low.endswith(".flac"):
        return True
    ext = os.path.splitext(low)[1]
    if ext not in (*CONVERT_EXTS, *LOSSY_EXTS):
        return False
    return ext != ".m4a" or is_m4a_source(Path(dirpath) / name)


_counts = counts_as_source


def count_flacs(path: Path, limit: int = 20000) -> tuple[int, bool]:
    """Recursive FLAC count under ``path`` (bounded). Returns ``(count, capped)``."""
    count = 0
    seen = 0
    root = path.resolve()
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            seen += 1
            if _counts(dirpath, name):
                count += 1
            if seen >= limit:
                return count, True
        if not is_inside(root, Path(dirpath)):
            dirnames[:] = []
    return count, False


def scan_album_dirs(path: Path, disc_re: re.Pattern[str], limit: int = 20000) -> tuple[int, bool, set[str]]:
    """Like :func:`count_flacs`, plus the album directories under ``path``: the directories that
    hold FLAC files (as absolute path strings), a disc-like folder (CD1, Disc 2...) counting as
    its parent."""
    count = 0
    seen = 0
    dirs: set[str] = set()
    root = path.resolve()
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        here = 0
        for name in filenames:
            seen += 1
            if _counts(dirpath, name):
                count += 1
                here += 1
            if seen >= limit:
                break
        if here:
            d = Path(dirpath)
            if disc_number(d.name, disc_re) is not None and d != path:
                d = d.parent
            dirs.add(str(d))
        if seen >= limit:
            return count, True, dirs
        if not is_inside(root, Path(dirpath)):
            dirnames[:] = []
    return count, False, dirs
