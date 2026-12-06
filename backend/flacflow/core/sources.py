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
from ..settings import Settings
from .paths import UnsafePathError, join_zip_rel, resolve_inside, split_zip_rel, to_rel

_lock = threading.Lock()
_active: dict[str, Path] = {}  # zip rel -> staging directory (at most the open workspace)


def register(zip_rel: str, staging: Path) -> None:
    with _lock:
        _active.clear()
        _active[zip_rel] = staging


def unregister() -> None:
    with _lock:
        _active.clear()


def staging_of(zip_rel: str) -> Path | None:
    with _lock:
        return _active.get(zip_rel)


def is_zip(ws: Workspace | None) -> bool:
    return ws is not None and ws.source_kind == "zip"


def resolve_source(settings: Settings, rel: str) -> Path:
    """Real path of a workspace file/folder identity (plain relative path or ``zip!inner``)."""
    return resolve_in(settings.source, rel)


def resolve_in(source: Path, rel: str) -> Path:
    z = split_zip_rel(rel)
    if z is None:
        return resolve_inside(source, rel)
    zip_rel, inner = z
    staging = staging_of(zip_rel)
    if staging is None:
        raise UnsafePathError("ZIP non estratto")
    return resolve_inside(staging, inner) if inner.strip("/") else staging.resolve()


def source_rel(settings: Settings, path: Path) -> str:
    """Inverse of :func:`resolve_source`: the identity of a path in the source or in staging."""
    return source_rel_in(settings.source, path)


def source_rel_in(source: Path, path: Path) -> str:
    with _lock:
        items = list(_active.items())
    rp = path.resolve()
    for zip_rel, staging in items:
        st = staging.resolve()
        if rp == st or rp.is_relative_to(st):
            return join_zip_rel(zip_rel, to_rel(st, rp))
    return to_rel(source, path)


def ws_root(settings: Settings, ws: Workspace) -> Path:
    """The folder that plays the workspace root: the source folder, or the staging directory."""
    if is_zip(ws):
        if not ws.staging_dir:
            raise UnsafePathError("ZIP non estratto")
        return Path(ws.staging_dir).resolve()
    return resolve_inside(settings.source, ws.root_rel) if ws.root_rel else settings.source.resolve()


def guard_dir(settings: Settings, ws: Workspace | None) -> Path | None:
    """Folder the export/archive destinations must stay clear of: the workspace folder, or the
    folder holding the ZIP (None when that is the source root, which is guarded anyway)."""
    if ws is None or not ws.root_rel:
        return None
    if is_zip(ws):
        parent = ws.root_rel.rsplit("/", 1)[0] if "/" in ws.root_rel else ""
        return settings.source / parent if parent else None
    return settings.source / ws.root_rel


def zip_path(settings: Settings, ws: Workspace) -> Path:
    return resolve_inside(settings.source, ws.root_rel)


def zip_problem(settings: Settings, ws: Workspace) -> str | None:
    """None while the ZIP is the one that was opened (same size and mtime), else why not."""
    if not is_zip(ws):
        return None
    try:
        st = zip_path(settings, ws).stat()
    except (OSError, UnsafePathError):
        return "Lo ZIP sorgente non è più disponibile"
    if st.st_size != ws.zip_size or st.st_mtime_ns != ws.zip_mtime_ns:
        return "Lo ZIP sorgente è cambiato dopo l'apertura: riaprilo"
    return None
