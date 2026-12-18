"""Archive rules (DESIGN 18.6): where the originals of an album go, depending on where it came from.

A rule is ``{source, destination, keep_from}``: ``source`` is a folder relative to the source root
(``Qobuz``), ``destination`` a folder inside the archive roots and ``keep_from`` the part of the album's
path that is kept below the destination:

* ``source_root`` - the whole path from the source root (``Qobuz/Artist/Album``), the default;
* ``rule_folder`` - the path from the rule's folder (``Artist/Album``);
* ``artist`` - the album folder and its immediate parent (``Artist/Album``)
* ``album`` - only the album folder (``Album``).

The album folder's path relative to the source root is matched against the rules: the longest ``source``
(by path segments, case-sensitive like the filesystem) wins; when none matches, the default applies (the
archive folder of the general settings, ``source_root``). Pure functions plus the stored setting: nothing
here touches the files.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

from sqlmodel import Session

from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from .export import destinations as dst
from .export import profiles as prof

SETTING_ARCHIVE_RULES = "archive_rules"
KEEP_FROM = ("source_root", "rule_folder", "artist", "album")
DEFAULT_KEEP_FROM = "source_root"
MAX_RULES = 200


def norm_source(raw: Any) -> str | None:
    """A rule's source folder as a clean POSIX path relative to the source root; None when unusable
    (not a text, empty, absolute, ``..``, NUL). ``/`` and ``\\`` separate, empty and ``.`` parts vanish."""
    if not isinstance(raw, str) or "\x00" in raw:
        return None
    parts = [p for p in raw.strip().replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or ".." in parts or raw.strip().startswith(("/", "\\")):
        return None
    return "/".join(parts)


def _guard(settings: Settings, session: Session, ws_dir: Path | None, extra_bases: list[str] | None = None) -> dst.Guard:
    if extra_bases is None:
        return dst.archive_guard(settings, session, ws_dir)
    return dst.Guard(
        settings, ws_dir,
        extra=dst.export_extras(settings, [*dst.export_base_paths(session), *extra_bases]),
        with_archive=False,
    )


def validate_rules(
    session: Session, settings: Settings, raw: Any, ws_dir: Path | None = None
) -> list[dict[str, str]]:
    """Normalized rules or ``LocalizedValueError``: every destination passes the archive folder's checks
    (inside an archive root, clear of source/config/workspace/export folders, also by device/inode)."""
    guard = _guard(settings, session, ws_dir)
    out: list[dict[str, str]] = []
    for n, r in enumerate(validate_shape(raw), 1):
        resolved, err = dst.validate_archive_dir(settings, guard, r["destination"])
        if err is None and resolved is None:
            err = Msg("archive.rule_destination_empty")
        if err is not None:
            raise LocalizedValueError(Msg("archive.rule_destination", n=n, source=r["source"], error=err))
        out.append({**r, "destination": str(resolved)})
    return out


def split_valid(
    session: Session, settings: Settings, raw: list[Any], extra_bases: list[str] | None = None
) -> tuple[list[dict[str, str]], list[Msg]]:
    """Settings import: the rules whose destination is usable on this installation, and a warning for each
    one dropped (like base folders, the document stays portable). Shape errors raise."""
    guard = _guard(settings, session, None, extra_bases)
    keep: list[dict[str, str]] = []
    warnings: list[Msg] = []
    for r in validate_shape(raw):
        resolved, err = dst.validate_archive_dir(settings, guard, r["destination"])
        if err is None and resolved is None:
            err = Msg("archive.rule_destination_empty")
        if err is not None:
            warnings.append(Msg("imp.warn_archive_rule", source=r["source"], path=r["destination"], error=err))
        else:
            keep.append({**r, "destination": str(resolved)})
    return keep, warnings


def validate_shape(raw: Any) -> list[dict[str, str]]:
    """Everything but the destination's usability (that depends on the installation)."""
    if not isinstance(raw, list) or len(raw) > MAX_RULES:
        raise LocalizedValueError(Msg("archive.rules_list"))
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for n, r in enumerate(raw, 1):
        if not isinstance(r, dict) or not {"source", "destination"} <= set(r):
            raise LocalizedValueError(Msg("archive.rule_shape", n=n))
        source = norm_source(r["source"])
        if source is None:
            raise LocalizedValueError(Msg("archive.rule_source", n=n))
        if source in seen:
            raise LocalizedValueError(Msg("archive.rule_source_dup", n=n, source=source))
        seen.add(source)
        keep_from = r.get("keep_from", DEFAULT_KEEP_FROM)
        if keep_from not in KEEP_FROM:
            raise LocalizedValueError(Msg("archive.rule_keep_from", n=n))
        dest = r["destination"]
        if not isinstance(dest, str):
            raise LocalizedValueError(Msg("archive.rule_shape", n=n))
        out.append({"source": source, "destination": dest.strip(), "keep_from": keep_from})
    return out


def get_rules(session: Session) -> list[dict[str, str]]:
    """The stored rules (tolerant: a damaged entry is skipped)."""
    val = prof.get_setting(session, SETTING_ARCHIVE_RULES)
    out: list[dict[str, str]] = []
    for r in val if isinstance(val, list) else []:
        if not isinstance(r, dict):
            continue
        source = norm_source(r.get("source"))
        dest = r.get("destination")
        keep_from = r.get("keep_from", DEFAULT_KEEP_FROM)
        if source is None or not isinstance(dest, str) or keep_from not in KEEP_FROM:
            continue
        out.append({"source": source, "destination": dest, "keep_from": keep_from})
    return out


def rule_views(
    session: Session, settings: Settings, ws_dir: Path | None = None
) -> list[dict[str, Any]]:
    """Rules for the settings page; ``error`` appears only for a stored rule that no longer validates
    (the environment changed)."""
    guard = dst.archive_guard(settings, session, ws_dir)
    out: list[dict[str, Any]] = []
    for r in get_rules(session):
        _res, err = dst.validate_archive_dir(settings, guard, r["destination"])
        out.append({**r, "error": err} if err is not None else dict(r))
    return out


def match(rules: list[dict[str, str]], album_rel: str) -> dict[str, str] | None:
    """The rule with the longest ``source`` that is a prefix of ``album_rel`` by path segments."""
    parts = tuple(p for p in album_rel.split("/") if p)
    best: dict[str, str] | None = None
    best_len = -1
    for r in rules:
        src = tuple(r["source"].split("/"))
        if len(src) <= len(parts) and parts[: len(src)] == src and len(src) > best_len:
            best, best_len = r, len(src)
    return best


def archived_rel(
    target_rel: str,
    album_rel: str,
    rule_source: str | None,
    keep_from: str,
    *,
    is_dir: bool,
    is_zip: bool,
    source_name: str,
) -> PurePosixPath:
    """Path of ``target_rel`` (a folder, a file or a ZIP, relative to the source root) below the destination.

    ``album_rel`` is the album folder it belongs to (for a ZIP, the ZIP itself). Files that would land
    loose in the destination, as well as a rule folder that is the album itself, keep the album folder's
    name, so an album never loses its folder.
    """
    parts = [p for p in target_rel.split("/") if p]
    album_parts = [p for p in album_rel.split("/") if p]
    if parts[: len(album_parts)] != album_parts:  # (a track moved to another album: use where it lies)
        album_parts = parts if is_dir else parts[:-1]
    album_name = album_parts[-1] if album_parts else (source_name or "source")
    if keep_from == "album":
        cut = max(len(album_parts) - 1, 0)
    elif keep_from == "artist":
        cut = max(len(album_parts) - 2, 0)
    elif keep_from == "rule_folder" and rule_source:
        cut = len(rule_source.split("/"))
    else:
        cut = 0
    kept = parts[cut:]
    if is_zip:
        return PurePosixPath(*kept) if kept else PurePosixPath(parts[-1])
    if not kept:  # the target is the anchor itself (a rule folder that is the album)
        kept = [album_name]
    elif len(kept) == 1 and not is_dir:
        kept = [album_name, kept[0]]  # a file lying directly in the anchor
    return PurePosixPath(*kept)
