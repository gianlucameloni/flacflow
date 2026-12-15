"""Export roots and per-destination base paths: validation and overlap safety (DESIGN 12.6).

* *Roots* are the container paths FlacFlow may write to (``FLACFLOW_EXPORT_ROOTS``).
* A *base path* is the folder one destination of an export profile writes into; it must be inside
  a root.
* Neither may overlap the source folder, the config folder or the workspace folder. Paths are
  compared normalized AND by filesystem identity ``(st_dev, st_ino)``, so the same disk mounted
  twice under different names (Unraid bind mounts) is recognised. What identity can and cannot
  see is documented on :class:`Guard`.
"""

from __future__ import annotations

import logging
import os
import stat
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ...i18n import LocalizedValueError, Msg, render
from ...settings import Settings

log = logging.getLogger("flacflow.export")

Ident = tuple[int, int]

# bounded search for "the source is somewhere below this folder" through a bind mount
BELOW_MAX_DEPTH = 2
BELOW_MAX_DIRS = 2000


def ident(p: Path) -> Ident | None:
    """``(st_dev, st_ino)`` of ``p`` (symlinks followed); None when it does not exist."""
    try:
        st = os.stat(p)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def walk_up(p: Path) -> Iterator[Path]:
    """``p`` and every ancestor up to ``/``."""
    cur = p
    while True:
        yield cur
        if cur.parent == cur:
            return
        cur = cur.parent


def is_link_stat(st: os.stat_result) -> bool:
    """Recognize symbolic links and Windows junctions without following them."""
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def inside(root: Path, p: Path) -> bool:
    """``p`` is ``root`` or below it (both already resolved)."""
    return p == root or p.is_relative_to(root)


def _find_below(root: Path, targets: dict[Ident, str]) -> str | None:
    """Label of a target whose identity is that of a directory under ``root`` (bounded BFS)."""
    queue: deque[tuple[Path, int]] = deque([(root, 0)])
    seen = 0
    while queue:
        cur, depth = queue.popleft()
        if depth >= BELOW_MAX_DEPTH:
            continue
        try:
            entries = list(os.scandir(cur))
        except OSError:
            continue
        for e in entries:
            try:
                if not e.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            seen += 1
            eid = ident(Path(e.path))
            hit = targets.get(eid) if eid is not None else None
            if hit is not None:
                return hit
            if seen >= BELOW_MAX_DIRS:
                return None
            queue.append((Path(e.path), depth + 1))
    return None


def _never_written(kind: str) -> Msg:
    return Msg("guard.never_reference" if kind == "reference" else "guard.never_source")


def _to(kind: str) -> Msg:
    return Msg(f"guard.to.{kind}")


def _name(kind: str) -> Msg:
    return Msg(f"guard.name.{kind}")


class Guard:
    """Overlap checks against the source, config and workspace folders.

    Detected:

    * a path equal to / inside / containing one of them, by normalized (resolved) path;
    * a path that is, or lies inside, one of them **by identity**: walking up from the path (inside
      its own mount) some directory has the ``(st_dev, st_ino)`` of the source / config /
      workspace root (the same disk mounted twice, e.g. ``/mnt/user/Music/Acquisti`` on ``/source``
      and on ``/export/x``);
    * a path that contains one of them by identity when walking up from *that* folder reaches the
      path (same mount), or when the folder is found within the first two levels under the path
      (bounded search, only on the same device).

    Per output directory (:meth:`dir_problem`, used by the planner for every directory FlacFlow
    would write into) every ancestor-or-self is compared with the identities, which catches a
    bind-mounted source nested at any depth below a base path.

    Not detectable: a base path that is an ancestor of the source through a *different* mount
    when the source is nested deeper than two levels below it and no output directory passes
    through it; and mounts of different filesystems, whose identities never match.
    """

    def __init__(
        self,
        settings: Settings,
        ws_dir: Path | None = None,
        extra: Sequence[tuple[str, Path]] = (),
        with_archive: bool = True,
        with_reference: bool = True,
    ) -> None:
        """``extra``: further ``(kind, path)`` entries (``guard.to.<kind>`` / ``guard.name.<kind>``) that must stay
        clear (the archive checks pass the export roots and base paths); ``with_archive``: the
        archive roots count as forbidden too (export side of DESIGN 12.7); the valid reference
        roots (read-only, DESIGN 14.13) are always forbidden unless ``with_reference`` is off."""
        # (kind, resolved path)
        entries: list[tuple[str, Path]] = []
        src = settings.source.resolve()
        if ws_dir is not None:
            wd = ws_dir.resolve()
            if wd != src:
                entries.append(("workspace", wd))
        entries.append(("source", src))
        entries.append(("config", settings.config.resolve()))
        if settings.staging is not None:
            entries.append(("staging", settings.staging_dir.resolve()))
        if with_archive:
            for ar in settings.archive_root_paths:
                entries.append(("archive", ar.resolve()))
        if with_reference:
            for rr in forbidden_reference_roots(settings):
                entries.append(("reference", rr.resolve()))
        for kind, p in extra:
            entries.append((kind, p.resolve()))
        self.entries = [(kind, p, ident(p)) for kind, p in entries]
        self._own: dict[Path, Msg | None] = {}

    def _identity_match(self, aid: Ident) -> str | None:
        for kind, _p, fid in self.entries:
            if fid is not None and fid == aid:
                return kind
        return None

    def static_problem(self, path: Path) -> Msg | None:
        """Why a base path / root may not be used (None when it is fine)."""
        rp = path.resolve()
        for kind, f, _fid in self.entries:
            to, name = _to(kind), _name(kind)
            if inside(f, rp):
                return Msg("guard.overlap_equals" if rp == f else "guard.overlap_inside", to=to, path=f, name=name)
            if inside(rp, f):
                return Msg("guard.overlap_contains", to=to, path=f, name=name)
        for anc in walk_up(rp):
            aid = ident(anc)
            if aid is not None and (kind := self._identity_match(aid)) is not None:
                return Msg("guard.overlap_same_mount", to=_to(kind), path=anc)
        pid = ident(rp)
        if pid is None:
            return None
        for kind, f, _fid in self.entries:
            for anc in walk_up(f):
                if ident(anc) == pid:
                    return Msg("guard.overlap_contains_mount", to=_to(kind), name=_name(kind))
        targets = {fid: kind for kind, _p, fid in self.entries if fid is not None and fid[0] == pid[0]}
        if targets and (kind := _find_below(rp, targets)) is not None:
            return Msg("guard.overlap_contained_mount", to=_to(kind))
        return None

    def _own_problem(self, d: Path) -> Msg | None:
        if d in self._own:
            return self._own[d]
        problem: Msg | None = None
        aid = ident(d)
        if aid is not None:
            kind = self._identity_match(aid)
            if kind is not None:
                problem = Msg("guard.dir_inside", name=_name(kind), path=d, never=_never_written(kind))
        self._own[d] = problem
        return problem

    def dir_problem(self, directory: Path) -> Msg | None:
        """Why FlacFlow must not write into ``directory`` (None when it may)."""
        d = directory.resolve()
        for kind, f, _fid in self.entries:
            if inside(f, d):
                return Msg("guard.dir_inside", name=_name(kind), path=f, never=_never_written(kind))
        for anc in walk_up(d):
            if (p := self._own_problem(anc)) is not None:
                return p
        return None


def is_absolute_path(raw: str) -> bool:
    return isinstance(raw, str) and "\x00" not in raw and Path(raw).is_absolute()


def validate_base(
    settings: Settings, guard: Guard, raw: str, destination: str
) -> tuple[Path | None, Msg | None]:
    """``(resolved base path, None)`` or ``(None, error message)`` for a profile's base path.

    An empty value means the destination default. The returned path is resolved (symlinks
    followed), inside an allowed root and clear of the source / config / workspace folders.
    """
    label: Msg | str = Msg("dest.flac_lite") if destination == "flac_lite" else Msg("dest.phone_any") if destination == "opus" else destination.upper()
    raw = (raw or "").strip()
    if not raw and settings.default_base_opt(destination) is None:
        return None, Msg("dest.base_choose", label=label)
    base = settings.default_base(destination) if not raw else Path(raw)
    if raw and not is_absolute_path(raw):
        return None, Msg("dest.base_not_absolute", label=label)
    if ".." in base.parts:
        return None, Msg("dest.base_dotdot", label=label)
    resolved = Path(os.path.normpath(base)).resolve()
    roots = [r.resolve() for r in settings.allowed_roots]
    if not any(inside(r, resolved) for r in roots):
        listed = ", ".join(str(r) for r in settings.allowed_roots)
        return None, Msg("dest.base_outside_roots", label=label, path=resolved, roots=listed)
    problem = guard.static_problem(resolved)
    if problem:
        return None, Msg("dest.base_problem", label=label, path=resolved, problem=problem)
    return resolved, None


def nested_problems(bases: dict[str, Path], labels: dict[str, Any]) -> list[Msg]:
    """Errors for destinations whose base path lies inside another destination's base path (equal
    paths are the shared-destination case and are allowed)."""
    out: list[Msg] = []
    items = list(bases.items())
    for i, (a, pa) in enumerate(items):
        for b, pb in items[i + 1:]:
            if pa == pb:
                continue
            if pa.is_relative_to(pb):
                inner, outer = a, b
            elif pb.is_relative_to(pa):
                inner, outer = b, a
            else:
                continue
            out.append(Msg("dest.nested", inner=labels[inner], inner_path=bases[inner],
                           outer=labels[outer], outer_path=bases[outer]))
    return out


def inside_allowed_root(settings: Settings, path: Path) -> bool:
    rp = path.resolve()
    return any(inside(r.resolve(), rp) for r in settings.allowed_roots)


# ------------------------------------------------------------------ roots


@dataclass
class RootStatus:
    path: str
    exists: bool
    writable: bool
    error: Msg | None
    # usable but worth knowing: the root itself is read-only, the volumes mounted inside it are not
    warning: Msg | None = None

    def view(self) -> dict[str, object]:
        return {"path": self.path, "exists": self.exists, "writable": self.writable, "error": self.error, "warning": self.warning}


ROOT_ENV = {"export": "FLACFLOW_EXPORT_ROOTS", "archive": "FLACFLOW_ARCHIVE_ROOTS"}


def writable_subfolders(root: Path, limit: int = 5) -> list[Path]:
    """Writable direct subfolders of a read-only ``root``: typically volumes mounted inside a folder of
    the image (``/export/flac`` and ``/export/mp3`` inside a root-owned ``/export``)."""
    out: list[Path] = []
    try:
        children = sorted(root.iterdir())
    except OSError:
        return out
    for c in children:
        if c.is_dir() and not c.is_symlink() and os.access(c, os.W_OK | os.X_OK):
            out.append(c)
            if len(out) >= limit:
                break
    return out


def export_extras(settings: Settings, bases: Sequence[Path | str] = ()) -> list[tuple[str, Path]]:
    """Guard entries for the export roots and the given export base paths (archive checks)."""
    extra = [("export_root", r) for r in settings.allowed_roots]
    extra += [("export_base", Path(b)) for b in bases if b]
    return extra


def export_base_paths(session: Session) -> list[str]:
    """Every base path of every export profile (resolved only when used)."""
    from ...db.models import ExportProfile

    out: list[str] = []
    for p in session.exec(select(ExportProfile)).all():
        for cfg in (p.flac, p.mp3, p.opus, p.flac_lite):
            bp = (cfg or {}).get("base_path")
            if isinstance(bp, str) and bp and bp not in out:
                out.append(bp)
    return out


def check_roots(settings: Settings, create: bool = False, kind: str = "export") -> list[RootStatus]:
    """Status of every allowed root of ``kind`` (``export`` | ``archive`` | ``reference``); with
    ``create`` missing ones are created (startup, never the reference roots). Archive roots also
    may not overlap the export roots; reference roots overlap none of them (DESIGN 14.13)."""
    if kind == "reference":
        return reference_status(settings)
    if kind == "archive":
        guard = Guard(settings, extra=export_extras(settings), with_archive=False)
    else:
        # a reference root nested in an export root must not invalidate the export root itself:
        # writes into the reference root stay refused by dir_problem / base path validation
        guard = Guard(settings, with_reference=False)
    out: list[RootStatus] = []
    for root in settings.roots_for(kind):
        error: Msg | None = None
        if create and not root.exists():
            try:
                root.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                error = Msg("root.cannot_create", error=exc.strerror or str(exc))
        exists = root.is_dir()
        if error is None and root.exists() and not exists:
            error = Msg("path.not_dir")
        if error is None:
            problem = guard.static_problem(root)
            if problem:
                error = Msg("root.problem", problem=problem)
        writable = exists and os.access(root, os.W_OK | os.X_OK)
        warning: Msg | None = None
        if error is None and exists and not writable:
            subs = writable_subfolders(root)
            if subs:
                warning = Msg("root.only_subfolders_writable", path=str(root), subdirs=", ".join(str(s) for s in subs),
                              env=ROOT_ENV.get(kind, "FLACFLOW_EXPORT_ROOTS"))  # fmt: skip
            else:
                error = Msg("path.not_writable")
        out.append(RootStatus(str(root), exists, writable, error, warning))
    return out


def _reference_guard(settings: Settings) -> Guard:
    extra = export_extras(settings)
    extra.append(("staging", settings.staging_dir))
    return Guard(settings, extra=extra, with_reference=False)


def reference_status(settings: Settings) -> list[RootStatus]:
    """Status of every configured reference root: read-only, so ``writable`` is always False and an
    error means the root is ignored (missing, not readable, or overlapping /source, /config, the
    staging, the export roots or the archive roots; by path and by inode like 12.6)."""
    if not settings.reference_root_paths:
        return []
    guard = _reference_guard(settings)
    out: list[RootStatus] = []
    for root in settings.reference_root_paths:
        error: Msg | None = None
        if not root.exists():
            error = Msg("path.missing_mount")
        elif not root.is_dir():
            error = Msg("path.not_dir")
        elif not os.access(root, os.R_OK | os.X_OK):
            error = Msg("path.not_readable")
        else:
            problem = guard.static_problem(root)
            if problem:
                error = Msg("root.problem", problem=problem)
        out.append(RootStatus(str(root), root.is_dir(), False, error))
    return out


def forbidden_reference_roots(settings: Settings) -> list[Path]:
    """Every configured reference root that exists: never written, whether or not it is usable for
    reading (fail closed: an "ignored" root keeps its write protection)."""
    return [r for r in settings.reference_root_paths if r.exists()]


def effective_reference_roots(settings: Settings) -> list[Path]:
    """The reference roots that passed every check (the others are ignored). For reading only: the
    write protection uses :func:`forbidden_reference_roots`."""
    if not settings.reference_root_paths:
        return []
    ok = {s.path for s in reference_status(settings) if s.error is None}
    return [r for r in settings.reference_root_paths if str(r) in ok]


def startup_check(settings: Settings) -> list[RootStatus]:
    """Create/validate the roots at startup; problems are logged, never fatal (they surface again
    as blocking plan errors and in the settings page)."""
    statuses = check_roots(settings, create=True)
    for s in statuses:
        if s.error:
            log.error("Radice di export %s: %s", s.path, render(s.error, "it"))
        elif s.warning:
            log.warning("Radice di export %s: %s", s.path, render(s.warning, "it"))
        else:
            log.info("Radice di export %s: ok", s.path)
    for s in check_roots(settings, create=True, kind="archive"):
        if s.error:
            log.error("Radice d'archivio %s: %s", s.path, render(s.error, "it"))
        elif s.warning:
            log.warning("Radice d'archivio %s: %s", s.path, render(s.warning, "it"))
        else:
            log.info("Radice d'archivio %s: ok", s.path)
    for s in reference_status(settings):
        if s.error:
            log.warning("Radice di riferimento %s ignorata: %s", s.path, render(s.error, "it"))
        else:
            log.info("Radice di riferimento %s: ok (sola lettura)", s.path)
    return statuses


def readable_roots(settings: Settings) -> list[Path]:
    """Folders FlacFlow may read for Confronto and Verifica cartella: export + valid reference."""
    out = list(settings.allowed_roots)
    out += [r for r in effective_reference_roots(settings) if r not in out]
    return out


def _path_has_links(path: Path) -> bool:
    return any(is_link_stat(parent.lstat()) for parent in walk_up(path))


def _player_root_problem(status: RootStatus) -> Msg | None:
    if not status.exists:
        return Msg("path.missing_mount")
    if _path_has_links(Path(status.path)):
        return Msg("player_copy.unsafe")
    if status.error is not None and status.error.code == "path.not_writable":
        return None  # The source picker must allow an approved read-only export root.
    return status.error


def list_subfolders(
    settings: Settings, guard: Guard, path: str, kind: str = "export"
) -> dict[str, object]:
    """Subfolders of ``path`` (inside an allowed root of ``kind``); empty ``path`` lists the roots.

    ``kind`` is ``export``, ``archive``, ``reference`` (the valid reference roots only) or
    ``check`` (export and reference roots: the read-only picker of Verifica cartella)."""
    player = kind == "player"
    if kind == "reference":
        roots_list = effective_reference_roots(settings)
    elif kind == "check":
        roots_list = readable_roots(settings)
    else:
        roots_list = settings.roots_for("export" if player else kind)
    if not path.strip():
        if kind in ("reference", "check"):
            statuses = [s for s in check_roots(settings) if kind == "check"]
            statuses += [s for s in reference_status(settings) if s.error is None]
        else:
            statuses = check_roots(settings, kind="export" if player else kind)
        return {
            "path": "",
            "parent": None,
            "is_root": False,
            "entries": [
                {
                    "name": s.path, "path": s.path, "is_root": True,
                    "blocked": _player_root_problem(s) if player else s.error,
                }
                for s in statuses
            ],
        }
    p = Path(os.path.normpath(path))
    if not is_absolute_path(path) or ".." in Path(path).parts:
        raise LocalizedValueError(Msg("path.invalid"))
    if player and _path_has_links(p):
        raise LocalizedValueError(Msg("player_copy.unsafe"))
    rp = p.resolve()
    roots = [r.resolve() for r in roots_list]
    if not any(inside(r, rp) for r in roots):
        raise LocalizedValueError(Msg("path.outside_roots"))
    if not rp.is_dir():
        raise FileNotFoundError(str(rp))
    entries = []
    for e in sorted(os.scandir(rp), key=lambda e: e.name.casefold()):
        if e.name.startswith(".") or not e.is_dir(follow_symlinks=not player):
            continue
        if player and is_link_stat(e.stat(follow_symlinks=False)):
            continue
        child = Path(e.path).resolve()
        if not any(inside(r, child) for r in roots):
            continue  # symlink leaving the roots
        entries.append({
            "name": e.name,
            "path": str(rp / e.name),
            "blocked": guard.dir_problem(child),
            "is_root": False,
        })
    is_root = rp in roots
    return {
        "path": str(rp),
        "parent": None if is_root else str(rp.parent),
        "is_root": is_root,
        "blocked": guard.dir_problem(rp),
        "entries": entries,
    }


# ------------------------------------------------------------------ archive (DESIGN 12.7)


def archive_guard(settings: Settings, session: Session, ws_dir: Path | None = None) -> Guard:
    """Guard for the archive folder: source, config, workspace, export roots and export base paths
    are all forbidden (by path and by identity)."""
    return Guard(
        settings, ws_dir,
        extra=export_extras(settings, export_base_paths(session)),
        with_archive=False,
    )


def validate_archive_dir(
    settings: Settings, guard: Guard, raw: str
) -> tuple[Path | None, Msg | None]:
    """``(resolved folder, None)`` or ``(None, error)``. An empty value means "not configured"
    and returns ``(None, None)``. The folder must be inside an archive root and clear of every
    guarded folder; it need not exist yet (it is created when used)."""
    raw = (raw or "").strip()
    if not raw:
        return None, None
    if not settings.archive_root_paths:
        return None, Msg("archive.no_root")
    if not is_absolute_path(raw):
        return None, Msg("archive.not_absolute")
    if ".." in Path(raw).parts:
        return None, Msg("archive.dotdot")
    resolved = Path(os.path.normpath(raw)).resolve()
    roots = [r.resolve() for r in settings.archive_root_paths]
    if not any(inside(r, resolved) for r in roots):
        listed = ", ".join(str(r) for r in settings.archive_root_paths)
        return None, Msg("archive.outside_roots", path=resolved, roots=listed)
    problem = guard.static_problem(resolved)
    if problem:
        return None, Msg("archive.problem", path=resolved, problem=problem)
    return resolved, None
