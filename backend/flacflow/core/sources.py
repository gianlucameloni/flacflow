"""Where a workspace's files really live (DESIGN 13.2).

A folder workspace reads straight from ``/source``. A ZIP workspace reads from the extracted copy
in the staging area; its tracks are identified as ``<zip rel>!<inner path>`` (see
``core.paths``). This module is the only place that maps such an identity to a real path, and it
never resolves the ``!`` notation against ``/source``.
"""

from __future__ import annotations

import threading
from pathlib import Path

from ..db.models import Workspace
from ..i18n import Msg
from ..settings import Settings
from .paths import UnsafePathError, join_zip_rel, resolve_inside, split_staged_rel, to_rel

_lock = threading.Lock()
_active: dict[str, Path] = {}  # zip rel -> staging directory (at most the open workspace)


# converted sources (DESIGN 17.2): original identity -> the staged FLAC the workspace reads, and back
_converted: dict[str, Path] = {}
_converted_inv: dict[str, str] = {}


def register_converted(mapping: dict[str, Path]) -> None:
    with _lock:
        _converted.clear()
        _converted_inv.clear()
        for rel, staged in mapping.items():
            _converted[rel] = staged
            _converted_inv[str(staged.resolve())] = rel


def converted_staged(rel: str) -> Path | None:
    with _lock:
        return _converted.get(rel)


def resolve_original(settings: Settings, rel: str) -> Path:
    """The file the user owns (what cleanup moves or deletes), even for a converted source."""
    return resolve_inside(settings.source, rel)


def register(zip_rel: str, staging: Path) -> None:
    with _lock:
        _active.clear()
        _active[zip_rel] = staging


def attach(rel: str, staging: Path | None) -> None:
    with _lock:
        if staging:
            _active[rel] = staging
        else:
            _active.pop(rel, None)


def unregister() -> None:
    with _lock:
        _active.clear()
        _converted.clear()
        _converted_inv.clear()


def staging_of(zip_rel: str) -> Path | None:
    with _lock:
        return _active.get(zip_rel)


def is_zip(ws: Workspace | None) -> bool:
    return ws is not None and ws.source_kind == "zip"


def has_staged_tree(ws: Workspace | None) -> bool:
    return ws is not None and ws.source_kind in {"zip", "cue"}


def resolve_source(settings: Settings, rel: str) -> Path:
    """Real path of a workspace file/folder identity (plain relative path or ``zip!inner``)."""
    return resolve_in(settings.source, rel)


def resolve_in(source: Path, rel: str) -> Path:
    staged = converted_staged(rel)
    if staged is not None:  # a converted source reads from its FLAC in staging
        return staged
    z = split_staged_rel(rel)
    if z is None:
        return resolve_inside(source, rel)
    zip_rel, inner = z
    staging = staging_of(zip_rel)
    if staging is None:
        raise UnsafePathError(Msg("workspace.staging_missing" if zip_rel.lower().endswith(".cue") else "zip.not_extracted"))
    return resolve_inside(staging, inner) if inner.strip("/") else staging.resolve()


def source_rel(settings: Settings, path: Path) -> str:
    """Inverse of :func:`resolve_source`: the identity of a path in the source or in staging."""
    return source_rel_in(settings.source, path)


def source_rel_in(source: Path, path: Path) -> str:
    with _lock:
        items = list(_active.items())
        conv = _converted_inv.get(str(path.resolve()))
    if conv is not None:
        return conv
    rp = path.resolve()
    for zip_rel, staging in items:
        st = staging.resolve()
        if rp == st or rp.is_relative_to(st):
            return join_zip_rel(zip_rel, to_rel(st, rp))
    return to_rel(source, path)


def ws_root(settings: Settings, ws: Workspace) -> Path:
    """The folder that plays the workspace root: the source folder, or the staging directory."""
    if has_staged_tree(ws):
        if not ws.staging_dir:
            raise UnsafePathError(Msg("zip.not_extracted"))
        return Path(ws.staging_dir).resolve()
    return resolve_inside(settings.source, ws.root_rel) if ws.root_rel else settings.source.resolve()


def guard_dir(settings: Settings, ws: Workspace | None) -> Path | None:
    """Folder the export/archive destinations must stay clear of: the workspace folder, or the
    folder holding the ZIP (None when that is the source root, which is guarded anyway)."""
    if ws is None or not ws.root_rel:
        return None
    if has_staged_tree(ws):
        parent = ws.root_rel.rsplit("/", 1)[0] if "/" in ws.root_rel else ""
        return settings.source / parent if parent else None
    return settings.source / ws.root_rel


def zip_path(settings: Settings, ws: Workspace) -> Path:
    return resolve_inside(settings.source, ws.root_rel)


def mount_problems(settings: Settings, ws: Workspace) -> dict[str, Msg]:
    problems = {}
    for rel, item in ws.mounts.items():
        try:
            st = resolve_inside(settings.source, rel).stat()
            if item.get("cue"):
                image = resolve_inside(settings.source, item["image"]).stat()
                if image.st_size != item["image_size"] or image.st_mtime_ns != item["image_mtime"]:
                    problems[rel] = Msg("plan.source_changed")
            if st.st_size != item["size"] or st.st_mtime_ns != item["mtime"]:
                problems[rel] = Msg("zip.changed")
        except (OSError, UnsafePathError):
            problems[rel] = Msg("plan.source_missing" if item.get("cue") else "zip.missing")
    return problems


def zip_problem(settings: Settings, ws: Workspace) -> Msg | None:
    """None while the ZIP is the one that was opened (same size and mtime), else why not."""
    if not is_zip(ws):
        return None
    try:
        st = zip_path(settings, ws).stat()
    except (OSError, UnsafePathError):
        return Msg("zip.missing")
    if st.st_size != ws.zip_size or st.st_mtime_ns != ws.zip_mtime_ns:
        return Msg("zip.changed")
    return None
