"""Path safety: every client-supplied path must resolve inside its root."""

from pathlib import Path, PurePosixPath


class UnsafePathError(ValueError):
    pass


def resolve_inside(root: Path, rel: str) -> Path:
    """Resolve ``rel`` (a POSIX-style relative path) under ``root``.

    Rejects absolute paths, ``..`` components, NUL bytes and symlinks that escape ``root``.
    """
    if "\x00" in rel:
        raise UnsafePathError("invalid path")
    rel = rel.strip()
    pure = PurePosixPath(rel)
    if pure.is_absolute() or rel.startswith(("/", "\\")):
        raise UnsafePathError("absolute paths are not allowed")
    if ".." in pure.parts or ".." in rel.replace("\\", "/").split("/"):
        raise UnsafePathError("'..' is not allowed")
    root_resolved = root.resolve()
    target = (root_resolved / pure).resolve()
    if target != root_resolved and not target.is_relative_to(root_resolved):
        raise UnsafePathError("path escapes its root")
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
