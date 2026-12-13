"""Path safety: every client-supplied path must resolve inside its root."""

import re
from pathlib import Path, PurePosixPath

from ..i18n import LocalizedValueError, Msg


class UnsafePathError(LocalizedValueError):
    pass


def resolve_inside(root: Path, rel: str) -> Path:
    """Resolve ``rel`` (a POSIX-style relative path) under ``root``.

    Rejects absolute paths, ``..`` components, NUL bytes and symlinks that escape ``root``.
    """
    if "\x00" in rel:
        raise UnsafePathError(Msg("path.unsafe_invalid"))
    rel = rel.strip()
    pure = PurePosixPath(rel)
    if Path(rel).drive or pure.is_absolute() or rel.startswith(("/", "\\")):
        raise UnsafePathError(Msg("path.unsafe_absolute"))
    if ".." in pure.parts or ".." in rel.replace("\\", "/").split("/"):
        raise UnsafePathError(Msg("path.unsafe_dotdot"))
    root_resolved = root.resolve()
    target = (root_resolved / pure).resolve()
    if target != root_resolved and not target.is_relative_to(root_resolved):
        raise UnsafePathError(Msg("path.unsafe_escapes"))
    return target


def to_rel(root: Path, path: Path) -> str:
    """POSIX relative path of ``path`` under ``root`` ('' for the root itself)."""
    rel = path.resolve().relative_to(root.resolve())
    return "" if str(rel) == "." else rel.as_posix()


def is_inside(root: Path, path: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


# ------------------------------------------------------------------ ZIP notation (DESIGN 13.2)
# A track inside a ZIP is identified as ``<zip path relative to the source>!<inner path>``. That
# string is only an identity (history, badges, display): it is NEVER a real path under /source.
# ``core.sources.resolve_source`` maps it to the extracted copy in the staging area.

ZIP_SEP = "!"
_ZIP_RE = re.compile(r"^(.+?\.zip)!(.*)$", re.IGNORECASE | re.DOTALL)


def split_zip_rel(rel: str) -> tuple[str, str] | None:
    """``(zip_rel, inner)`` for ``Acquisti/x.zip!Album/01.flac``; None for an ordinary path."""
    m = _ZIP_RE.match(rel)
    return (m.group(1), m.group(2)) if m else None


_CUE_RE = re.compile(r"^(.+?\.cue)!(\d{2}\.flac)?$", re.IGNORECASE | re.DOTALL)


def split_staged_rel(rel: str) -> tuple[str, str] | None:
    cue = _CUE_RE.match(rel)
    return (cue.group(1), cue.group(2) or "") if cue else split_zip_rel(rel)


def join_zip_rel(zip_rel: str, inner: str) -> str:
    return f"{zip_rel}{ZIP_SEP}{inner}"


def logical_rel(rel: str) -> str:
    """The path as the user thinks of it inside its source: the inner path for a ZIP member
    (the ZIP behaves like a folder root), the path itself otherwise."""
    z = split_staged_rel(rel)
    return z[1] if z else rel


def folder_name(rel: str) -> str:
    """Last component of a folder path; the ZIP's name (no extension) for the ZIP root."""
    z = split_staged_rel(rel)
    if z is None:
        return rel.rsplit("/", 1)[-1]
    zip_rel, inner = z
    if inner.strip("/") == "":
        name = zip_rel.rsplit("/", 1)[-1]
        return Path(name).stem
    return inner.rstrip("/").rsplit("/", 1)[-1]


def parent_rel(rel: str) -> str:
    """Folder identity of a file identity (``zip!`` for a member at the ZIP root)."""
    z = split_staged_rel(rel)
    if z is None:
        return rel.rsplit("/", 1)[0] if "/" in rel else ""
    zip_rel, inner = z
    return join_zip_rel(zip_rel, inner.rsplit("/", 1)[0] if "/" in inner else "")
