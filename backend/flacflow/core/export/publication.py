"""Publish a finished temporary file; recovery must never replace a concurrent arrival."""
import ctypes
import errno
import os
import sys
from contextvars import ContextVar
from pathlib import Path

from . import diagnostics

recovery_write: ContextVar[bool] = ContextVar("recovery_write", default=False)


def publish(tmp: Path, dest: Path) -> None:
    from ..activity import publishing

    diagnostics.phase("publish")
    with publishing(tmp, dest):
        _publish(tmp, dest)


def _publish(tmp: Path, dest: Path) -> None:
    if recovery_write.get():
        try:
            os.link(tmp, dest)
        except FileExistsError:
            raise
        except OSError as exc:
            if exc.errno not in (errno.ENOTSUP, errno.EPERM, errno.ENOSYS, errno.EINVAL):
                raise
            rename_exclusive(tmp, dest)
        else:
            tmp.unlink()
    else:
        os.replace(tmp, dest)


def _move_new(source: Path | str, dest: Path | str, *, dir_fd: int | None = None) -> None:
    """Atomically move an entry when the destination name is unoccupied."""
    if os.name == "nt":
        # Windows rename fails when the destination exists.
        os.rename(source, dest)
    elif dir_fd is None or not _rename_new(dir_fd, os.fsencode(source), os.fsencode(dest)):
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))


def rename_exclusive(source: Path, dest: Path) -> None:
    """Atomic no-replace for absolute paths, including directories crossing parent folders."""
    # The directory descriptors are ignored for absolute names (AT_FDCWD).
    _move_new(source.absolute(), dest.absolute(), dir_fd=-2 if sys.platform == "darwin" else -100)


def move_player_backup(source: Path | str, dest: Path | str, *, dir_fd: int | None = None) -> None:
    """Reserve or restore a player backup in the same directory without replacing a file."""
    if Path(source).parent != Path(dest).parent or not any(
        p.match("FlacFlow previous *.backup") for p in (Path(source), Path(dest))
    ):
        raise OSError(errno.EINVAL, "Unexpected player backup path")
    _move_new(source, dest, dir_fd=dir_fd)


def publish_new(tmp: Path | str, dest: Path | str, *, dir_fd: int | None = None) -> None:
    """Publish a verified player transfer within its destination directory."""
    if Path(tmp).parent != Path(dest).parent or not Path(tmp).match(".flacflow-player-*.part"):
        raise OSError(errno.EINVAL, "Unexpected player transfer path")
    try:
        _move_new(tmp, dest, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno != errno.ENOTSUP or os.name == "nt":
            raise
        os.link(tmp, dest, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)


def _rename_new(fd: int, source: bytes, dest: bytes) -> bool:
    """Use a native no-replace rename when supported by the filesystem."""
    libc = ctypes.CDLL(None, use_errno=True)
    name, flags = ("renameatx_np", 0x4) if sys.platform == "darwin" else ("renameat2", 0x1)
    rename = getattr(libc, name, None)
    if rename is None:
        return False
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(fd, source, fd, dest, flags) == 0:
        return True
    error = ctypes.get_errno()
    if error in (errno.ENOSYS, errno.ENOTSUP, errno.EINVAL):
        return False
    raise OSError(error, os.strerror(error), os.fsdecode(dest))
