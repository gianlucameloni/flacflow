"""ZIP archives as workspace sources (DESIGN 13.2): inspection, safety checks, staged extraction.

The ZIP itself is never modified. ``inspect_zip`` reads the central directory only (cheap, safe
to call from the folder browser); ``extract`` copies the useful members into a staging directory
with zip-slip protection, never creating links, and verifying every member's CRC (``zipfile``
checks it while reading) and its declared size.
"""

from __future__ import annotations

import contextlib
import os
import posixpath
import re
import secrets
import shutil
import stat
import time
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..settings import Settings

AUDIO_EXT = (".flac",)
IMAGE_EXT = (".jpg", ".jpeg", ".png")
EXTRA_EXT = (".pdf", ".cue", ".log", ".txt")  # kept for the "extra files" export feature
WANTED_EXT = AUDIO_EXT + IMAGE_EXT + EXTRA_EXT
BROWSE_ENTRY_CAP = 20000
MARKER = ".flacflow-staging"  # written in every staging dir: only dirs with it are ever purged
_STAGING_NAME = re.compile(r"^\d+-[0-9a-f]{12}$")
_DRIVE = re.compile(r"^[A-Za-z]:")
BOMB_MIN_ENTRY = 8 * 1024**2  # the per-entry ratio guard ignores small members


class ZipImportError(Exception):
    """The ZIP cannot be opened as a workspace (message is shown to the user)."""


class ZipCancelled(Exception):
    pass


@dataclass
class Member:
    info: zipfile.ZipInfo
    dest: str  # normalized POSIX inner path


@dataclass
class ZipPlan:
    members: list[Member] = field(default_factory=list)  # to extract
    total_bytes: int = 0  # uncompressed size of ``members``
    flac_count: int = 0
    warnings: list[str] = field(default_factory=list)
    entry_count: int = 0
    skipped: int = 0  # members ignored (not wanted)


def normalize_member(name: str) -> str | None:
    """Safe POSIX inner path of a member name, '' for directories/blank, raises on zip-slip.

    Backslashes count as separators (Windows-made archives and traversal tricks alike)."""
    if "\x00" in name:
        raise ZipImportError(f"nome non sicuro nello ZIP: {name!r}")
    n = name.replace("\\", "/")
    if n.startswith("/") or _DRIVE.match(n):
        raise ZipImportError(f"percorso assoluto nello ZIP: {name!r}")
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise ZipImportError(f"percorso con «..» nello ZIP: {name!r}")
    return "/".join(parts)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _hidden(parts: list[str]) -> bool:
    return parts[0] == "__MACOSX" or any(p.startswith(".") for p in parts)


def _open(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, EOFError, ValueError, NotImplementedError) as exc:
        raise ZipImportError("File ZIP non valido o danneggiato") from exc


def inspect_zip(path: Path, settings: Settings) -> ZipPlan:
    """Validate ``path`` and list what would be extracted. Raises ``ZipImportError``."""
    zf = _open(path)
    with zf:
        infos = zf.infolist()
        if len(infos) > settings.zip_max_entries:
            raise ZipImportError(
                f"Lo ZIP contiene troppi elementi ({len(infos)}, massimo {settings.zip_max_entries})"
            )
        plan = ZipPlan(entry_count=len(infos))
        seen: set[str] = set()
        total_all = 0
        symlinks = 0
        zip_size = max(path.stat().st_size, 1)
        for info in infos:
            if info.flag_bits & 0x1:
                raise ZipImportError("Lo ZIP è protetto da password (membri cifrati): non supportato")
            dest = normalize_member(info.filename)
            if info.is_dir() or not dest:
                continue
            total_all += info.file_size
            if info.file_size >= BOMB_MIN_ENTRY and info.file_size > settings.zip_max_ratio * max(
                info.compress_size, 1
            ):
                raise ZipImportError(f"Rapporto di compressione sospetto («{dest}»): ZIP rifiutato")
            if _is_symlink(info):
                symlinks += 1
                continue
            parts = dest.split("/")
            if _hidden(parts) or not dest.lower().endswith(WANTED_EXT):
                plan.skipped += 1
                continue
            key = dest.casefold()
            if key in seen:
                raise ZipImportError(f"Nome duplicato nello ZIP: «{dest}»")
            seen.add(key)
            plan.members.append(Member(info, dest))
            plan.total_bytes += info.file_size
            if dest.lower().endswith(AUDIO_EXT):
                plan.flac_count += 1
        if total_all > settings.zip_max_bytes:
            raise ZipImportError(
                f"Lo ZIP è troppo grande ({_gb(total_all)} decompresso, massimo {_gb(settings.zip_max_bytes)})"
            )
        if total_all > settings.zip_max_ratio * zip_size and total_all >= BOMB_MIN_ENTRY:
            raise ZipImportError("Rapporto di compressione sospetto: ZIP rifiutato")
        if symlinks:
            plan.warnings.append(f"{symlinks} collegamenti simbolici nello ZIP ignorati")
        if plan.flac_count == 0:
            raise ZipImportError("Lo ZIP non contiene file FLAC")
        return plan


def _gb(n: int) -> str:
    return f"{n / 1024**3:.1f} GB"


def check_free_space(settings: Settings, plan: ZipPlan) -> None:
    """The staging area must hold the extracted files plus a margin."""
    base = settings.staging_dir
    base.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(base).free
    need = plan.total_bytes + settings.zip_free_margin
    if free < need:
        raise ZipImportError(
            f"Spazio insufficiente nell'area di staging: servono {_gb(need)}, disponibili {_gb(free)}"
        )


def check_staging_location(settings: Settings) -> None:
    """The staging area must not overlap /source (it is wiped selectively, but never there)."""
    st = settings.staging_dir.resolve()
    src = settings.source.resolve()
    if st == src or st.is_relative_to(src) or src.is_relative_to(st):
        raise ZipImportError("FLACFLOW_STAGING non valida: non può sovrapporsi alla cartella sorgente")


def new_staging_dir(settings: Settings, ws_id: int) -> Path:
    check_staging_location(settings)
    base = settings.staging_dir
    base.mkdir(parents=True, exist_ok=True)
    d = base / f"{ws_id}-{secrets.token_hex(6)}"
    d.mkdir()
    (d / MARKER).write_text("flacflow staging\n")
    return d


def remove_staging(path: str | Path | None) -> None:
    """Delete a staging directory (only one created by ``new_staging_dir``)."""
    if not path:
        return
    p = Path(path)
    if p.is_dir() and not p.is_symlink() and (p / MARKER).is_file():
        shutil.rmtree(p, ignore_errors=True)


def purge_orphans(settings: Settings, keep: str | Path | None) -> list[str]:
    """Remove staging directories that no workspace references; returns what was removed."""
    base = settings.staging_dir
    removed: list[str] = []
    if not base.is_dir():
        return removed
    keep_p = Path(keep).resolve() if keep else None
    for d in base.iterdir():
        if not _STAGING_NAME.match(d.name) or d.is_symlink() or not d.is_dir():
            continue
        if not (d / MARKER).is_file() or (keep_p is not None and d.resolve() == keep_p):
            continue
        shutil.rmtree(d, ignore_errors=True)
        removed.append(d.name)
    return removed


def extract(
    zip_path: Path,
    plan: ZipPlan,
    staging: Path,
    cancelled: Callable[[], bool],
    on_progress: Callable[[int, int], None] | None = None,
) -> None:
    """Extract ``plan.members`` into ``staging``. Raises ``ZipCancelled`` / ``ZipImportError``;
    the caller removes the staging directory on failure."""
    root = staging.resolve()
    done = 0
    zf = _open(zip_path)
    with zf:
        for m in plan.members:
            if cancelled():
                raise ZipCancelled
            target = Path(os.path.normpath(root / m.dest))
            if not target.is_relative_to(root) or posixpath.isabs(m.dest):
                raise ZipImportError(f"percorso non sicuro nello ZIP: {m.dest!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            try:
                with zf.open(m.info) as src, open(target, "xb") as out:
                    while chunk := src.read(1 << 20):
                        written += len(chunk)
                        if written > m.info.file_size:  # the directory lied about the size
                            raise ZipImportError(f"Dimensione incoerente nello ZIP: «{m.dest}»")
                        out.write(chunk)
                        done += len(chunk)
                        if on_progress:
                            on_progress(done, plan.total_bytes)
                        if cancelled():
                            raise ZipCancelled
            except zipfile.BadZipFile as exc:  # CRC mismatch, truncated data
                raise ZipImportError(f"ZIP danneggiato («{m.dest}»: {exc})") from exc
            except (RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
                raise ZipImportError(f"ZIP non leggibile («{m.dest}»: {exc})") from exc
            if written != m.info.file_size:
                raise ZipImportError(f"Dimensione incoerente nello ZIP: «{m.dest}»")
            with contextlib.suppress(OSError, ValueError, OverflowError):
                ts = time.mktime((*m.info.date_time, 0, 0, -1))
                os.utime(target, (ts, ts))


def browse_info(path: Path, disc_re: re.Pattern[str]) -> dict[str, object]:
    """Cheap listing data for the folder browser (central directory only, entries capped):
    ``{flac_count, capped, size, album_dirs}``; ``size`` is the uncompressed total of the entries
    seen, ``album_dirs`` the inner folders holding FLACs (a disc-like folder counting as its parent;
    '' for the ZIP root). Raises ``ZipImportError`` for an unreadable ZIP."""
    from .scan import disc_number

    zf = _open(path)
    with zf:
        count = size = 0
        dirs: set[str] = set()
        capped = False
        for i, info in enumerate(zf.infolist()):
            if i >= BROWSE_ENTRY_CAP:
                capped = True
                break
            if info.is_dir():
                continue
            size += info.file_size
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p]
            if (
                not parts
                or name.startswith("/")
                or ".." in parts
                or _is_symlink(info)
                or _hidden(parts)
                or not name.lower().endswith(".flac")
            ):
                continue
            count += 1
            folder = parts[:-1]
            if folder and disc_number(folder[-1], disc_re) is not None:
                folder = folder[:-1]
            dirs.add("/".join(folder))
        return {"flac_count": count, "capped": capped, "size": size, "album_dirs": dirs}


def count_members(path: Path) -> int:
    """Number of file entries (not directories) in the ZIP; 0 when unreadable."""
    try:
        with zipfile.ZipFile(path) as zf:
            return sum(1 for i in zf.infolist() if not i.is_dir())
    except (zipfile.BadZipFile, OSError, ValueError):
        return 0
