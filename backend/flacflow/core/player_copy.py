"""Incremental, verified copies to a mounted export folder."""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import posixpath
import re
import shutil
import stat
import sys
import threading
import unicodedata
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, BinaryIO, Literal
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from ..config_lock import lock_config
from ..db.models import PlayerCopyRecord
from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from .events import EventBus
from .export import destinations as dst
from .export.publication import move_player_backup, publish_new
from .folder_check import AUDIO_EXTS

log = logging.getLogger(__name__)
DIRECTORY_FDS = os.open in os.supports_dir_fd and os.scandir in os.supports_fd
SUPPORTED = DIRECTORY_FDS or os.name == "nt"
DIRECT_COPY_FALLBACK = sys.platform == "darwin" and DIRECTORY_FDS
FILE_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
Status = Literal["missing", "present", "conflict", "update"]
DEVICE_MARKER = ".flacflow-player-id"
Fingerprint = tuple[int, int, int, int, int]
PLAYLIST_EXTS = {".m3u", ".m3u8"}
MAX_PLAYLIST_BYTES = 4 * 1024 * 1024
CHUNK = 1024 * 1024


class CopyError(LocalizedValueError):
    pass


class Cancelled(Exception):
    pass


def _check(stop: threading.Event) -> None:
    if stop.is_set():
        raise Cancelled


def _fingerprint(st: os.stat_result) -> Fingerprint:
    # CPython 3.12 on Windows exposes creation time as ctime for stat(path)
    # but file change time for fstat(fd). Compare the explicit birth time there.
    stamp = st.st_birthtime_ns if os.name == "nt" else st.st_ctime_ns
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, stamp


@dataclass
class Directory:
    path: Path
    fd: int | None

    def name(self, part: str) -> str | Path:
        return self.path / part if self.fd is None else part

    def info(self, part: str) -> os.stat_result:
        return os.stat(self.name(part), dir_fd=self.fd, follow_symlinks=False)

    def open(self, part: str, flags: int, mode: int = 0o666) -> int:
        return os.open(self.name(part), flags, mode, dir_fd=self.fd)

    def identity(self) -> dst.Ident:
        st = self.path.lstat() if self.fd is None else os.fstat(self.fd)
        if dst.is_link_stat(st):
            raise CopyError(Msg("player_copy.unsafe"))
        if not stat.S_ISDIR(st.st_mode):
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), self.path)
        return st.st_dev, st.st_ino

    def free(self) -> int:
        if self.fd is None:
            return shutil.disk_usage(self.path).free
        stats = os.fstatvfs(self.fd)
        return stats.f_bavail * stats.f_frsize


def _mac_filesystem(directory: Directory) -> str:
    """Identify the opened mount without probing it with a write."""
    if sys.platform != "darwin" or directory.fd is None:
        return ""
    import ctypes

    # Darwin sys/mount.h, struct statfs64. Keep the two mount paths and
    # reserved words in the output buffer even though we only need the type.
    class StatFS64(ctypes.Structure):
        _fields_ = [
            ("sizes", ctypes.c_uint32 * 2),
            ("counts", ctypes.c_uint64 * 5),
            ("fsid", ctypes.c_int32 * 2),
            ("attributes", ctypes.c_uint32 * 4),
            ("fstypename", ctypes.c_char * 16),
            ("paths", ctypes.c_char * 2048),
            ("reserved", ctypes.c_uint32 * 8),
        ]

    info = StatFS64()
    fstatfs = getattr(ctypes.CDLL(None), "fstatfs64", None)
    if fstatfs is None or fstatfs(directory.fd, ctypes.byref(info)) != 0:
        return ""
    return info.fstypename.decode("ascii", errors="replace")


@contextmanager
def _directory(
    start: Directory, parts: tuple[str, ...], *, device: int | None = None,
    protected: set[dst.Ident] | None = None, create: bool = False,
) -> Iterator[Directory]:
    current = Directory(start.path, None if start.fd is None else os.dup(start.fd))
    try:
        for part in parts:
            if current.fd is None:
                current.identity()
            if create:
                with suppress(FileExistsError):
                    os.mkdir(current.name(part), dir_fd=current.fd)
            child = current.path / part
            if current.fd is None:
                current = Directory(child, None)
            else:
                fd = current.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                os.close(current.fd)
                current = Directory(child, fd)
            identity = current.identity()
            if device is not None and (identity[0] != device or identity in (protected or ())):
                raise CopyError(Msg("player_copy.unsafe"))
        yield current
    finally:
        if current.fd is not None:
            os.close(current.fd)


@contextmanager
def _absolute(path: Path) -> Iterator[Directory]:
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY) if DIRECTORY_FDS else None
    try:
        with _directory(Directory(Path(path.anchor), fd), path.parts[1:]) as child:
            yield child
    finally:
        if fd is not None:
            os.close(fd)


def _path(settings: Settings, raw: str) -> Path:
    path = Path(raw)
    if not dst.is_absolute_path(raw) or ".." in path.parts:
        raise CopyError(Msg("player_copy.folder"))
    if not any(dst.inside(root, path) for root in settings.allowed_roots):
        raise CopyError(Msg("player_copy.roots"))
    return path


@dataclass
class Folders:
    source: Path
    target: Path
    source_dir: Directory
    target_dir: Directory
    protected: set[dst.Ident]
    source_id: dst.Ident
    target_id: dst.Ident
    filesystem: str


@contextmanager
def _folders(settings: Settings, source_raw: str, target_raw: str) -> Iterator[Folders]:
    if not SUPPORTED:
        raise CopyError(Msg("player_copy.unsupported"))
    source, target = _path(settings, source_raw), _path(settings, target_raw)
    if dst.inside(source, target) or dst.inside(target, source):
        raise CopyError(Msg("player_copy.overlap"))
    with _absolute(source) as source_dir, _absolute(target) as target_dir:
        source_id, target_id = source_dir.identity(), target_dir.identity()
        if (
            source_id in {dst.ident(p) for p in dst.walk_up(target)}
            or target_id in {dst.ident(p) for p in dst.walk_up(source)}
        ):
            raise CopyError(Msg("player_copy.overlap"))
        guard = dst.Guard(settings, extra=(("staging", settings.staging_dir),))
        for path in (source, target):
            if problem := guard.static_problem(path):
                raise CopyError(problem)
        if not os.access(target, os.W_OK | os.X_OK):
            raise CopyError(Msg("path.not_writable"))
        protected = {identity for _, _, identity in guard.entries if identity is not None}
        yield Folders(source, target, source_dir, target_dir, protected, source_id, target_id, _mac_filesystem(target_dir))


@dataclass(frozen=True)
class Selection:
    albums: tuple[str, ...] = ()
    playlists: tuple[str, ...] = ()


@dataclass
class Candidate:
    parts: tuple[str, ...]
    source: Fingerprint
    target: Fingerprint | None
    status: Status
    baseline: str | None = None
    checksum: str | None = None

    @property
    def path(self) -> str:
        return "/".join(self.parts)


@dataclass
class Plan:
    entries: list[Candidate]
    source_dirs: set[dst.Ident]
    token: str
    free: int
    ignored: int
    direct: bool

    @property
    def required_bytes(self) -> int:
        written = peak = 0
        for entry in self.copies:
            size = entry.source[2]
            written += size
            # macOS exFAT needs the staged file until its final copy verifies.
            extra = size if self.direct and entry.status == "missing" else 0
            peak = max(peak, written + extra)
        return peak

    @property
    def copies(self) -> list[Candidate]:
        return [entry for entry in self.entries if entry.status in ("missing", "update")]

    def view(self) -> dict[str, Any]:
        groups = {
            status: [entry for entry in self.entries if entry.status == status]
            for status in ("missing", "present", "conflict", "update")
        }
        return {
            "token": self.token,
            "free": self.free,
            "required_bytes": self.required_bytes,
            "ignored_playlist_entries": self.ignored,
            "bytes": sum(entry.source[2] for entry in self.copies),
            "counts": {key: len(rows) for key, rows in groups.items()},
            "samples": {key: [entry.path for entry in rows[:20]] for key, rows in groups.items()},
        }


@contextmanager
def _file(
    folder: Directory, name: str, fingerprint: Fingerprint, *, check_after: bool = True,
) -> Iterator[BinaryIO]:
    if dst.is_link_stat(folder.info(name)):
        raise CopyError(Msg("player_copy.unsafe"))
    flags = os.O_RDONLY | FILE_FLAGS | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(folder.open(name, flags), "rb") as file:
        st = os.fstat(file.fileno())
        if not stat.S_ISREG(st.st_mode) or _fingerprint(st) != fingerprint:
            raise CopyError(Msg("player_copy.stale"))
        yield file
        if check_after and _fingerprint(os.fstat(file.fileno())) != fingerprint:
            raise CopyError(Msg("player_copy.stale"))


def _digest(file: BinaryIO, stop: threading.Event, output: BinaryIO | None = None) -> bytes:
    sha = hashlib.sha256()
    while data := file.read(CHUNK):
        _check(stop)
        sha.update(data)
        if output is not None:
            output.write(data)
    return sha.digest()


def _source_files(
    folders: Folders, source_dirs: set[dst.Ident], stop: threading.Event, *, playlists: bool = False,
) -> Iterator[tuple[tuple[str, ...], Fingerprint]]:
    device = folders.source_id[0]
    suffixes = set(AUDIO_EXTS) | PLAYLIST_EXTS if playlists else AUDIO_EXTS
    pending: list[tuple[str, ...]] = [()]
    while pending:
        _check(stop)
        parts = pending.pop()
        with _directory(folders.source_dir, parts, device=device, protected=folders.protected) as fd:
            identity = fd.identity()
            if identity in source_dirs or identity == folders.target_id:
                raise CopyError(Msg("player_copy.overlap"))
            source_dirs.add(identity)
            with os.scandir(fd.path if fd.fd is None else fd.fd) as entries:
                for entry in entries:
                    _check(stop)
                    # Windows DirEntry.stat can omit the device and inode. Use the same
                    # metadata source as the subsequent mount and fingerprint checks.
                    st = fd.info(entry.name)
                    if dst.is_link_stat(st):
                        raise CopyError(Msg("player_copy.unsafe"))
                    if entry.name.startswith("."):
                        continue
                    relative = (*parts, entry.name)
                    if stat.S_ISDIR(st.st_mode):
                        pending.append(relative)
                    elif Path(entry.name).suffix.lower() in suffixes:
                        if not stat.S_ISREG(st.st_mode) or st.st_dev != device:
                            raise CopyError(Msg("player_copy.unsafe"))
                        yield relative, _fingerprint(st)


def _compare(
    folders: Folders, parts: tuple[str, ...], source: Fingerprint, protected: set[dst.Ident],
    known: PlayerCopyRecord | None, stop: threading.Event,
) -> Candidate:
    try:
        with _directory(
            folders.target_dir, parts[:-1], device=folders.target_id[0], protected=protected,
        ) as dest:
            st = dest.info(parts[-1])
            target = _fingerprint(st)
            if dst.is_link_stat(st) or not stat.S_ISREG(st.st_mode):
                return Candidate(parts, source, target, "conflict")
            if known is not None and known.source_stat != json.dumps(source):
                with (
                    _directory(
                        folders.source_dir, parts[:-1], device=folders.source_id[0], protected=folders.protected,
                    ) as original,
                    _file(original, parts[-1], source) as file,
                ):
                    source_hash = _digest(file, stop).hex()
                if source_hash != known.sha256:
                    with _file(dest, parts[-1], target) as file:
                        target_hash = _digest(file, stop).hex()
                    if target_hash == known.sha256:
                        return Candidate(parts, source, target, "update", known.sha256, source_hash)
                    return Candidate(parts, source, target, "conflict")
            status = "present" if target[2] == source[2] else "conflict"
            return Candidate(parts, source, target, status)
    except FileNotFoundError:
        return Candidate(parts, source, None, "missing")
    except OSError as exc:
        if exc.errno not in (errno.ENOTDIR, errno.ELOOP):
            raise
        return Candidate(parts, source, None, "conflict")


def _playlist_paths(
    folders: Folders, parts: tuple[str, ...], identity: Fingerprint, stop: threading.Event,
) -> Iterator[str | None]:
    with (
        _directory(folders.source_dir, parts[:-1], device=folders.source_id[0], protected=folders.protected) as folder,
        _file(folder, parts[-1], identity) as file,
    ):
        data = file.read(MAX_PLAYLIST_BYTES + 1)
    if len(data) > MAX_PLAYLIST_BYTES:
        raise CopyError(Msg("player_copy.playlist_large", path="/".join(parts)))
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError as exc:
        raise CopyError(Msg("player_copy.playlist_encoding", path="/".join(parts))) from exc
    for line in lines:
        _check(stop)
        entry = line.strip().replace("\\", "/")
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("/") or PureWindowsPath(entry).drive or "://" in entry or "\x00" in entry:
            yield None
            continue
        relative = posixpath.normpath(posixpath.join(*parts[:-1], entry))
        yield relative if relative != ".." and not relative.startswith("../") else None


def _select(
    folders: Folders, files: list[tuple[tuple[str, ...], Fingerprint]],
    selection: Selection, stop: threading.Event,
) -> tuple[list[tuple[tuple[str, ...], Fingerprint]], list[tuple[str, Fingerprint]], int]:
    tracks = {"/".join(parts): (parts, identity) for parts, identity in files if Path(parts[-1]).suffix.lower() in AUDIO_EXTS}
    lists = {"/".join(parts): (parts, identity) for parts, identity in files if Path(parts[-1]).suffix.lower() in PLAYLIST_EXTS}
    parents = {"/".join(parts[:-1]) for parts, _ in tracks.values()}
    if not set(selection.albums) <= parents or not set(selection.playlists) <= lists.keys():
        raise CopyError(Msg("player_copy.selection_changed"))

    albums = set(selection.albums)
    picked = {path for path, (parts, _) in tracks.items() if "/".join(parts[:-1]) in albums}
    chosen_lists = []
    ignored = 0
    for playlist in selection.playlists:
        parts, fingerprint = lists[playlist]
        chosen_lists.append((playlist, fingerprint))
        for path in _playlist_paths(folders, parts, fingerprint, stop):
            if path is not None and path in tracks:
                picked.add(path)
            else:
                ignored += 1
    return [tracks[path] for path in sorted(picked)], chosen_lists, ignored


def _make_plan(
    folders: Folders, stop: threading.Event, selection: Selection | None,
    device: str | None, known: dict[str, PlayerCopyRecord], review=None,
) -> Plan:
    source_dirs: set[dst.Ident] = set()
    files = sorted(_source_files(folders, source_dirs, stop, playlists=selection is not None))
    selected_lists: list[tuple[str, Fingerprint]] = []
    ignored = 0
    if selection is not None:
        files, selected_lists, ignored = _select(folders, files, selection, stop)
    protected = source_dirs | folders.protected
    # A portable player may use a case-insensitive filesystem. Ambiguous source paths
    # are conflicts even if the corresponding target slot is currently empty.
    spellings: dict[tuple[str, ...], set[tuple[str, ...]]] = {}
    for parts, _source in files:
        for n in range(1, len(parts) + 1):
            prefix = parts[:n]
            folded = tuple(unicodedata.normalize("NFC", part).casefold() for part in prefix)
            spellings.setdefault(folded, set()).add(prefix)
    ambiguous = {prefix for variants in spellings.values() if len(variants) > 1 for prefix in variants}
    entries = []
    if review:
        review.total = len(files)
    for parts, source in files:
        _check(stop)
        entry = (
            Candidate(parts, source, None, "conflict")
            if any(parts[:n] in ambiguous for n in range(1, len(parts) + 1))
            else _compare(folders, parts, source, protected, known.get("/".join(parts)), stop)
        )
        entries.append(entry)
        if review:
            review.done = len(entries)
    state = (
        str(folders.source), folders.source_id, str(folders.target), folders.target_id,
        (selection.albums, selected_lists) if selection is not None else None,
        device,
        [(entry.parts, entry.source, entry.target, entry.status, entry.baseline, entry.checksum) for entry in entries],
    )
    token = hashlib.sha256(json.dumps(state, ensure_ascii=True).encode()).hexdigest()
    direct = folders.filesystem == "exfat"
    return Plan(entries, source_dirs, token, folders.target_dir.free(), ignored, direct)


def _same_mount(path: Path, expected: dst.Ident) -> None:
    with _absolute(path) as current:
        if current.identity() != expected:
            raise CopyError(Msg("player_copy.stale"))


def _device_marker(folders: Folders) -> str | None:
    try:
        st = folders.target_dir.info(DEVICE_MARKER)
    except FileNotFoundError:
        return None
    if dst.is_link_stat(st) or not stat.S_ISREG(st.st_mode) or st.st_size != 32:
        return None
    with _file(folders.target_dir, DEVICE_MARKER, _fingerprint(st)) as file:
        marker = file.read(33).decode("ascii", errors="replace")
    return marker if re.fullmatch(r"[a-f0-9]{32}", marker) else None


def _create_marker(folders: Folders) -> str | None:
    _same_mount(folders.target, folders.target_id)
    marker = uuid4().hex
    try:
        fd = folders.target_dir.open(DEVICE_MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FILE_FLAGS)
    except FileExistsError:
        # Keep files created by someone else, including invalid markers.
        return None
    with os.fdopen(fd, "wb") as file:
        file.write(marker.encode("ascii"))
        file.flush()
        os.fsync(file.fileno())
    return marker


class PendingCopy(BaseModel):
    source: str
    target: str
    root: dst.Ident
    parent: dst.Ident
    device: str | None
    parts: tuple[str, ...]
    original: Fingerprint
    temporary: dst.Ident
    baseline: str | None
    checksum: str | None

    def matches(self, folders: Folders, device: str | None) -> bool:
        return (
            self.source == str(folders.source) and self.target == str(folders.target)
            and self.root == folders.target_id and self.device == device
            and bool(self.parts) and all(
                part and part not in {".", ".."} and Path(part).name == part
                and not PureWindowsPath(part).drive and "\x00" not in part for part in self.parts
            )
        )


def _existing(dest: Directory, name: str) -> Fingerprint | None:
    try:
        info = dest.info(name)
    except FileNotFoundError:
        return None
    if dst.is_link_stat(info) or not stat.S_ISREG(info.st_mode):
        raise CopyError(Msg("player_copy.unsafe"))
    return _fingerprint(info)


def _recover_copy(
    folders: Folders, dest: Directory, pending: PendingCopy, key: str, stop: threading.Event,
) -> bool:
    """Restore a displaced track exclusively. Only discard a proven copy of source bytes."""
    if dest.identity() != pending.parent:
        return False
    name = pending.parts[-1]
    backup = f"FlacFlow previous {key}.backup"
    tmp = f".flacflow-player-{key}.part"
    if pending.baseline and (old := _existing(dest, backup)):
        with _file(dest, backup, old) as previous:
            if _digest(previous, stop).hex() != pending.baseline:
                return False
        current = _existing(dest, name)
        if current is None:
            if _existing(dest, backup) != old:
                return False
            move_player_backup(dest.name(backup), dest.name(name), dir_fd=dest.fd)
        else:
            # Publication may have finished just before the process died.
            if current[:2] != pending.temporary:
                return False
            with _file(dest, name, current) as published:
                if _digest(published, stop).hex() != pending.checksum:
                    return False
            if _existing(dest, backup) != old or _existing(dest, name) != current:
                return False
            os.unlink(dest.name(backup), dir_fd=dest.fd)
    partial = _existing(dest, tmp)
    if partial is None:
        return True
    if partial[:2] != pending.temporary or partial[2] > pending.original[2]:
        return False
    with (
        _directory(folders.source_dir, pending.parts[:-1], device=folders.source_id[0],
                   protected=folders.protected) as src,
        _file(src, name, pending.original) as source,
        _file(dest, tmp, partial) as unfinished,
    ):
        while chunk := unfinished.read(CHUNK):
            _check(stop)
            if chunk != source.read(len(chunk)):
                return False
    if _existing(dest, tmp) != partial:
        return False
    os.unlink(dest.name(tmp), dir_fd=dest.fd)
    return True


def _publish_update(dest: Directory, tmp: str, previous: str, entry: Candidate, stop: threading.Event) -> None:
    name = entry.parts[-1]
    if entry.target is None or entry.baseline is None:
        raise CopyError(Msg("player_copy.stale"))
    # Keep the original open through the POSIX move so a racing arrival cannot
    # masquerade as the old entry, even on FAT where a move can change its inode.
    with _file(dest, name, entry.target, check_after=False) as old:
        if _digest(old, stop).hex() != entry.baseline or _fingerprint(os.fstat(old.fileno())) != entry.target:
            raise CopyError(Msg("player_copy.stale"))
        if os.name == "nt":
            old.close()
        move_player_backup(dest.name(name), dest.name(previous), dir_fd=dest.fd)
        try:
            fingerprint = _fingerprint(dest.info(previous))
            original_id = entry.target[:2] if old.closed else _fingerprint(os.fstat(old.fileno()))[:2]
            if fingerprint[:2] != original_id:
                raise CopyError(Msg("player_copy.stale"))
            with _file(dest, previous, fingerprint) as displaced:
                if _digest(displaced, stop).hex() != entry.baseline:
                    raise CopyError(Msg("player_copy.stale"))
            _check(stop)
            publish_new(dest.name(tmp), dest.name(name), dir_fd=dest.fd)
        except Exception:
            # A concurrent arrival wins the name. Preserve the displaced entry for recovery.
            try:
                move_player_backup(dest.name(previous), dest.name(name), dir_fd=dest.fd)
            except OSError as exc:
                raise CopyError(Msg("player_copy.backup_kept", path=entry.path, backup=previous)) from exc
            raise
        if _fingerprint(dest.info(previous)) != fingerprint:
            raise CopyError(Msg("player_copy.backup_kept", path=entry.path, backup=previous))
        os.unlink(dest.name(previous), dir_fd=dest.fd)


def _copy_exclusively(
    folders: Folders, dest: Directory, tmp: str, entry: Candidate,
    staged: Fingerprint, checksum: bytes, stop: threading.Event,
) -> None:
    """Finish a verified copy on macOS filesystems without exclusive rename or hard links."""
    _check(stop)
    if entry.source[2] > dest.free():
        raise CopyError(Msg("player_copy.direct_space"))
    name = entry.parts[-1]
    expected_dir = dest.identity()
    # Claim the final path with O_EXCL. An arrival between the preview and this
    # open wins, even on a case-insensitive mounted volume.
    fd = dest.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | FILE_FLAGS)
    with os.fdopen(fd, "w+b") as output:
        identity = _fingerprint(os.fstat(fd))[:2]
        try:
            with _file(dest, tmp, staged) as finished:
                if _digest(finished, stop, output) != checksum:
                    raise CopyError(Msg("player_copy.verify"))
            output.flush()
            os.fsync(fd)
            copied = _fingerprint(os.fstat(fd))
            output.seek(0)
            if _digest(output, stop) != checksum or copied[2] != entry.source[2]:
                raise CopyError(Msg("player_copy.verify"))
            _same_mount(folders.target, folders.target_id)
            with _directory(folders.target_dir, entry.parts[:-1], device=folders.target_id[0]) as current:
                if current.identity() != expected_dir or _fingerprint(current.info(name)) != copied:
                    raise CopyError(Msg("player_copy.stale"))
            _check(stop)
        except Exception:
            try:
                # The open handle keeps the FAT inode stable through verification and cleanup.
                if _fingerprint(dest.info(name))[:2] == identity:
                    os.unlink(dest.name(name), dir_fd=dest.fd)
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise CopyError(Msg("player_copy.direct_incomplete", path=entry.path)) from exc
            raise


def _open_stage(dest: Directory, tmp: str, filesystem: str) -> int:
    """Record a stable inode even on macOS FAT, where an empty file has a provisional one."""
    fd = dest.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | FILE_FLAGS)
    if filesystem != "msdos":
        return fd

    # Allocate the first cluster and close the last handle before journaling.
    # Prove we reopened our own file before writing any audio to it.
    marker = os.urandom(16)
    with os.fdopen(fd, "wb", buffering=0) as seed:
        try:
            if seed.write(marker) != len(marker):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        except OSError:
            if _fingerprint(dest.info(tmp))[:2] == _fingerprint(os.fstat(fd))[:2]:
                os.unlink(dest.name(tmp), dir_fd=dest.fd)
            raise
    fd = dest.open(tmp, os.O_RDWR | FILE_FLAGS | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size != len(marker) or os.read(fd, len(marker)) != marker:
            raise CopyError(Msg("player_copy.stale"))
        os.lseek(fd, 0, os.SEEK_SET)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _copy(
    folders: Folders, entry: Candidate, protected: set[dst.Ident], stop: threading.Event,
    journal: BinaryIO, key: str, marker: str | None,
) -> str:
    _check(stop)
    source_id, target_id = folders.source_id, folders.target_id
    _same_mount(folders.source, source_id)
    _same_mount(folders.target, target_id)
    parts, name = entry.parts[:-1], entry.parts[-1]
    device = target_id[0]
    with (
        _directory(folders.source_dir, parts, device=entry.source[0], protected=folders.protected) as src,
        _directory(folders.target_dir, parts, device=device, protected=protected, create=True) as dest,
    ):
        tmp = f".flacflow-player-{key}.part"
        dest_id = dest.identity()
        fd = _open_stage(dest, tmp, folders.filesystem)
        with os.fdopen(fd, "w+b") as output:
            temp_id = _fingerprint(os.fstat(fd))[:2]
            try:
                pending = PendingCopy(
                    source=str(folders.source), target=str(folders.target), root=target_id,
                    parent=dest_id, device=marker, parts=entry.parts, original=entry.source,
                    temporary=temp_id, baseline=entry.baseline, checksum=entry.checksum,
                )
                journal.write(pending.model_dump_json().encode())
                journal.flush()
                os.fsync(journal.fileno())
                with _file(src, name, entry.source) as original:
                    source_hash = _digest(original, stop, output)
                if folders.filesystem == "msdos" and output.tell() < 16:
                    output.truncate()  # A short file can be smaller than the FAT marker.
                if entry.checksum is not None and source_hash.hex() != entry.checksum:
                    raise CopyError(Msg("player_copy.stale"))
                output.flush()
                os.fsync(fd)
                written = _fingerprint(os.fstat(fd))
                if os.name == "nt":
                    # Windows can finalize the write timestamp when the last write handle closes.
                    output.close()
                    closed = _fingerprint(dest.info(tmp))
                    if closed[:3] != written[:3]:
                        raise CopyError(Msg("player_copy.stale"))
                    written = closed
                    reread = _file(dest, tmp, written)
                else:
                    # On macOS FAT32 reports a different inode once the last handle closes.
                    output.seek(0)
                    reread = nullcontext(output)
                with reread as verified:
                    if _digest(verified, stop) != source_hash or written[2] != entry.source[2]:
                        raise CopyError(Msg("player_copy.verify"))
                _same_mount(folders.target, target_id)
                with _directory(folders.target_dir, parts, device=device, protected=protected) as current:
                    if current.identity() != dest_id:
                        raise CopyError(Msg("player_copy.stale"))
                    _check(stop)
                    if _fingerprint(dest.info(tmp)) != written:
                        raise CopyError(Msg("player_copy.stale"))
                    try:
                        if entry.status == "update":
                            _publish_update(dest, tmp, f"FlacFlow previous {key}.backup", entry, stop)
                        else:
                            publish_new(dest.name(tmp), dest.name(name), dir_fd=dest.fd)
                    except OSError as exc:
                        if exc.errno not in (errno.ENOTSUP, errno.ENOSYS):
                            raise
                        if entry.status == "update":
                            raise CopyError(Msg("player_copy.update_unsupported")) from exc
                        if not DIRECT_COPY_FALLBACK:
                            raise CopyError(Msg("player_copy.publish_unsupported")) from exc
                        _copy_exclusively(folders, dest, tmp, entry, written, source_hash, stop)
                return source_hash.hex()
            finally:
                with suppress(FileNotFoundError):
                    if dest.fd is None:
                        output.close()
                        _same_mount(dest.path, dest_id)
                    if _fingerprint(dest.info(tmp))[:2] == temp_id:
                        os.unlink(dest.name(tmp), dir_fd=dest.fd)


class PlayerCopyManager:
    def __init__(self, settings: Settings, bus: EventBus, engine: Engine):
        self.settings = settings
        self.engine = engine
        self.journals = settings.config / "player-transfers"
        self.bus = bus
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.state: dict[str, Any] = {
            "supported": SUPPORTED, "phase": "idle", "done": 0, "total": 0,
            "target": "", "bytes_copied": 0, "error": None,
        }

    def view(self) -> dict[str, Any]:
        with self.lock:
            return dict(self.state)

    def is_running(self) -> bool:
        return self.view()["phase"] in ("checking", "copying")

    def _update(self, **fields: Any) -> None:
        with self.lock:
            self.state.update(fields)
        if "phase" in fields:
            self.bus.publish("player-copy.changed", {})

    def catalog(self, source: str, target: str) -> dict[str, Any]:
        with _folders(self.settings, source, target) as folders:
            albums: Counter[str] = Counter()
            playlists = []
            for parts, _ in _source_files(folders, set(), threading.Event(), playlists=True):
                if Path(parts[-1]).suffix.lower() in PLAYLIST_EXTS:
                    playlists.append("/".join(parts))
                else:
                    albums["/".join(parts[:-1])] += 1
            return {
                "albums": [{"path": path, "tracks": n} for path, n in sorted(albums.items())],
                "playlists": sorted(playlists),
            }

    def _recover(self, folders: Folders, device: str | None, stop: threading.Event) -> None:
        for path in self.journals.glob("*.json"):
            if not re.fullmatch("[a-f0-9]{32}", path.stem) or path.is_symlink():
                continue
            try:
                with path.open("r+b") as journal:
                    try:
                        lock_config(journal)
                    except OSError:
                        continue  # Another preview or transfer owns this entry.
                    pending = PendingCopy.model_validate_json(journal.read())
                    if not pending.matches(folders, device):
                        continue
                    _same_mount(folders.target, folders.target_id)
                    with _directory(
                        folders.target_dir, pending.parts[:-1], device=folders.target_id[0],
                        protected=folders.protected | {folders.source_id},
                    ) as dest:
                        if not _recover_copy(folders, dest, pending, path.stem, stop):
                            continue
                        # A crash can also separate publication from the database commit.
                        name = pending.parts[-1]
                        if (
                            pending.checksum and device
                            and (current := _existing(dest, name))
                            and current[:2] == pending.temporary
                        ):
                            with _file(dest, name, current) as published:
                                checksum = _digest(published, stop).hex()
                            if checksum == pending.checksum:
                                entry = Candidate(pending.parts, pending.original, current, "update")
                                self._record(folders, device, entry, checksum)
                path.unlink(missing_ok=True)
            except (OSError, ValueError):
                log.warning("Could not reconcile player transfer %s", path.stem)

    def _plan(
        self, folders: Folders, stop: threading.Event, selection: Selection | None, update: bool, review=None,
    ) -> tuple[Plan, str | None]:
        device = _device_marker(folders)
        self._recover(folders, device, stop)
        records: dict[str, PlayerCopyRecord] = {}
        if device is not None and update:
            with Session(self.engine) as session:
                rows = session.exec(select(PlayerCopyRecord).where(
                    PlayerCopyRecord.device_id == device,
                    PlayerCopyRecord.source_root == str(folders.source),
                ))
                records = {row.rel_path: row for row in rows}
        return _make_plan(folders, stop, selection, device, records, review), device

    def _record(self, folders: Folders, device: str, entry: Candidate, checksum: str) -> None:
        record = PlayerCopyRecord(
            device_id=device, source_root=str(folders.source), rel_path=entry.path,
            sha256=checksum, source_stat=json.dumps(entry.source),
        )
        with Session(self.engine) as session:
            session.merge(record)
            session.commit()

    def preview(
        self, source: str, target: str, selection: Selection | None = None, update: bool = False, review=None,
    ) -> dict[str, Any]:
        with _folders(self.settings, source, target) as folders:
            plan, _device = self._plan(folders, review.stop if review else threading.Event(), selection, update, review)
            return plan.view()

    def start(
        self, source: str, target: str, token: str, selection: Selection | None = None, update: bool = False,
    ) -> dict[str, Any]:
        if self.is_running():
            raise CopyError(Msg("player_copy.busy"))
        with _folders(self.settings, source, target):
            pass
        self.stop.clear()
        self._update(phase="checking", target=target, done=0, total=0, bytes_copied=0, error=None)
        self.thread = threading.Thread(target=self._run, args=(source, target, token, selection, update), daemon=True)
        self.thread.start()
        return self.view()

    def cancel(self, wait: bool = False) -> bool:
        if not self.is_running():
            return False
        self.stop.set()
        if wait and self.thread is not None:
            self.thread.join()
        return True

    def _run(self, source: str, target: str, token: str, selection: Selection | None, update: bool) -> None:
        error = None
        phase = "done"
        try:
            with _folders(self.settings, source, target) as folders:
                plan, device = self._plan(folders, self.stop, selection, update)
                if token != plan.token:
                    raise CopyError(Msg("player_copy.stale"))
                copies = plan.copies
                if plan.required_bytes > plan.free:
                    if plan.direct:
                        raise CopyError(Msg("player_copy.direct_space"))
                    raise CopyError(Msg("player_copy.space"))
                self._update(phase="copying", total=len(copies))
                protected = plan.source_dirs | folders.protected
                if copies:
                    self.journals.mkdir(exist_ok=True)
                written = 0
                for n, entry in enumerate(copies, start=1):
                    if _device_marker(folders) != device:
                        raise CopyError(Msg("player_copy.stale"))
                    key = uuid4().hex
                    path = self.journals / f"{key}.json"
                    with path.open("xb") as journal:
                        lock_config(journal)
                        checksum = _copy(folders, entry, protected, self.stop, journal, key, device)
                        if device is None and n == 1:
                            device = _create_marker(folders)
                        if device is not None and _device_marker(folders) == device:
                            self._record(folders, device, entry, checksum)
                    with suppress(OSError):
                        path.unlink(missing_ok=True)
                    written += entry.source[2]
                    self._update(done=n, bytes_copied=written)
        except Cancelled:
            phase = "cancelled"
        except CopyError as exc:
            phase, error = "error", exc.msg
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                msg = "player_copy.space"
            elif exc.errno in (errno.ENOENT, errno.EEXIST):
                msg = "player_copy.stale"
            else:
                msg = "player_copy.io"
            phase, error = "error", Msg(msg)
        except Exception:
            log.exception("Player copy failed")
            phase, error = "error", Msg("player_copy.io")
        finally:
            self._update(phase=phase, error=error)
            if self.view()["done"]:
                self.bus.publish("player-copy.finished", {})
