"""Export planner (DESIGN 6.2): output paths, blocking errors, existing files, plan token."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ...db.models import Album, EncoderProfile, ExportProfile, Track, Workspace
from ...settings import Settings
from .. import template as tpl
from ..paths import UnsafePathError, resolve_inside
from ..providers import load_book
from ..summary import album_summary
from .profiles import DestinationConfig, Mp3Config, sanitize_config

DESTINATIONS = ("flac", "mp3")
EXT = {"flac": "flac", "mp3": "mp3"}
REQUIRED_VARS = {"title", "track"}  # an empty value for these is always an error


class PlanError(Exception):
    pass


@dataclass
class PlanItem:
    track_id: int
    album_id: int
    destination: str
    src_rel: str
    path: str  # relative to the destination root ("" when it cannot be computed)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "album_id": self.album_id,
            "destination": self.destination,
            "src_rel": self.src_rel,
            "path": self.path,
            "errors": self.errors,
            "warnings": self.warnings,
            "exists": self.exists,
        }


@dataclass
class CoverItem:
    album_id: int
    destination: str
    path: str
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
        }


@dataclass
class ExportPlan:
    profile_id: int
    profile_name: str
    destinations: list[str]
    album_ids: list[int]
    items: list[PlanItem]
    covers: list[CoverItem]
    errors: list[str]  # plan-level blocking errors
    warnings: list[str]
    token: str
    albums: dict[int, str] = field(default_factory=dict)

    @property
    def error_count(self) -> int:
        return (
            len(self.errors)
            + sum(1 for i in self.items if i.errors)
            + sum(1 for c in self.covers if c.errors)
        )

    @property
    def existing_count(self) -> int:
        return sum(1 for i in self.items if i.exists) + sum(1 for c in self.covers if c.exists)

    def view(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "profile_id": self.profile_id,
            "profile_name": self.profile_name,
            "destinations": self.destinations,
            "album_ids": self.album_ids,
            "albums": {str(k): v for k, v in self.albums.items()},
            "errors": self.errors,
            "warnings": self.warnings,
            "error_count": self.error_count,
            "existing_count": self.existing_count,
            "item_count": len(self.items),
            "items": [i.view() for i in self.items],
            "covers": [c.view() for c in self.covers],
            "ok": self.error_count == 0,
        }


def dest_root(settings: Settings, destination: str) -> Path:
    return settings.export_flac if destination == "flac" else settings.export_mp3


def _norm_key(path: str) -> str:
    """Collision key: SMB is case-insensitive (and macOS normalizes unicode)."""
    return unicodedata.normalize("NFC", path).casefold()


def check_roots(settings: Settings, destinations: list[str]) -> list[str]:
    """Export roots must be separate from the source tree (and each other)."""
    errors: list[str] = []
    src = settings.source.resolve()
    roots = {d: dest_root(settings, d).resolve() for d in destinations}
    for d, r in roots.items():
        if r == src or r.is_relative_to(src) or src.is_relative_to(r):
            errors.append(f"La radice di export {d.upper()} si sovrappone alla cartella sorgente.")
    if len(roots) == 2:
        a, b = roots["flac"], roots["mp3"]
        if a == b or a.is_relative_to(b) or b.is_relative_to(a):
            errors.append("Le radici di export FLAC e MP3 si sovrappongono.")
    return errors


class _DirCache:
    """Case-insensitive existence checks on the destination, one listdir per directory."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._dirs: dict[str, dict[str, str]] = {}

    def _listing(self, rel_dir: str) -> dict[str, str]:
        if rel_dir not in self._dirs:
            p = self.root / rel_dir if rel_dir else self.root
            try:
                self._dirs[rel_dir] = {_norm_key(n): n for n in os.listdir(p)}
            except OSError:
                self._dirs[rel_dir] = {}
        return self._dirs[rel_dir]

    def lookup(self, rel: str) -> str | None:
        """Actual name of an existing entry matching ``rel`` (case-insensitively) or None.

        Intermediate components are matched case-insensitively too.
        """
        parts = rel.split("/")
        cur = ""
        for i, part in enumerate(parts):
            actual = self._listing(cur).get(_norm_key(part))
            if actual is None:
                return None
            cur = posixpath.join(cur, actual) if cur else actual
            if i < len(parts) - 1 and not (self.root / cur).is_dir():
                return None
        return cur

    def is_dir(self, rel: str) -> bool:
        return (self.root / rel).is_dir()


def _track_context(
    t: Track, album: Album, multidisc: bool, provider: str, ext: str
) -> tpl.TemplateContext:
    return tpl.TemplateContext(
        tags=t.current_tags,
        multidisc=multidisc,
        ext=ext,
        provider=provider,
        samplerate=t.sample_rate or None,
        bitdepth=t.bit_depth or None,
        suggested_disc=t.suggested_disc,
    )


def render_output(
    template: str, ctx: tpl.TemplateContext, cfg: tpl.SanitizeConfig, ext: str
) -> tuple[str, list[str], list[str]]:
    """``(relative path with extension, errors, warnings)`` for one track."""
    errors: list[str] = []
    warnings: list[str] = []
    res = tpl.render_path(template, ctx, cfg, reserve_last=len(ext) + 1)
    segments = list(res.segments)
    for seg in segments:
        if "/" in seg or "\\" in seg or "\x00" in seg or seg in (".", ".."):
            errors.append(f"Segmento di percorso non valido: «{seg}»")
    required = [v for v in res.empty_vars if {n.strip().casefold() for n in v.split("|")} & REQUIRED_VARS]
    for v in required:
        errors.append(f"Tag obbligatorio mancante per il template: {{{v}}}")
    others = [v for v in res.empty_vars if v not in required]
    if res.dropped and others:
        errors.append(
            "Segmento di percorso vuoto perché mancano: " + ", ".join(f"{{{v}}}" for v in others)
        )
    elif others:
        warnings.append("Valori vuoti: " + ", ".join(f"{{{v}}}" for v in others))
    if not segments:
        errors.append("Il template produce un percorso vuoto")
        return "", errors, warnings
    segments[-1] = f"{segments[-1]}.{ext}"
    return "/".join(segments), errors, warnings


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def make_plan(
    session: Session,
    ws: Workspace,
    settings: Settings,
    profile: ExportProfile,
    destinations: list[str],
    album_ids: list[int] | None = None,
) -> ExportPlan:
    destinations = [d for d in DESTINATIONS if d in destinations]
    if not destinations:
        raise PlanError("Nessuna destinazione selezionata")
    cfgs: dict[str, DestinationConfig] = {
        "flac": DestinationConfig(**profile.flac),
        "mp3": Mp3Config(**profile.mp3),
    }
    cfg = sanitize_config(session)
    plan_errors = check_roots(settings, destinations)
    plan_warnings: list[str] = []

    enc: EncoderProfile | None = None
    if "mp3" in destinations:
        mp3cfg = cfgs["mp3"]
        assert isinstance(mp3cfg, Mp3Config)
        if mp3cfg.encoder_profile_id is not None:
            enc = session.get(EncoderProfile, mp3cfg.encoder_profile_id)
        if enc is None:
            plan_errors.append("Il profilo di export non ha un profilo encoder MP3 valido.")

    by_album: dict[int, list[Track]] = {}
    for t in session.exec(
        select(Track).where(Track.workspace_id == ws.id).order_by(col(Track.album_id), col(Track.position))
    ).all():
        by_album.setdefault(t.album_id, []).append(t)
    albums = [
        a
        for a in session.exec(
            select(Album).where(Album.workspace_id == ws.id).order_by(col(Album.position))
        ).all()
        if by_album.get(a.id)  # type: ignore[arg-type]
    ]
    if album_ids is not None:
        wanted = set(album_ids)
        unknown = wanted - {a.id for a in albums}
        if unknown:
            raise PlanError(f"Album sconosciuti: {sorted(unknown)}")
        albums = [a for a in albums if a.id in wanted]
    if not albums:
        raise PlanError("Nessun album da esportare")

    book = load_book(session)
    source = settings.source
    items: list[PlanItem] = []
    covers: list[CoverItem] = []
    album_names: dict[int, str] = {}
    state: list[Any] = []
    caches = {d: _DirCache(dest_root(settings, d)) for d in destinations}
    seen: dict[tuple[str, str], list[PlanItem]] = {}

    for album in albums:
        tracks = by_album[album.id]  # type: ignore[index]
        summary = album_summary(album, tracks)
        album_names[album.id] = (  # type: ignore[index]
            f"{summary['artist'] or '?'} — {summary['name'] or summary['folder_name']}"
        )
        multidisc = tpl.album_is_multidisc([(t.current_tags, t.suggested_disc) for t in tracks])
        prov = book.providers.get(album.provider_id) if album.provider_id is not None else None
        for t in tracks:
            # the source must be unchanged since it was loaded
            src_errors: list[str] = []
            try:
                st = resolve_inside(source, t.rel_path).stat()
                if st.st_size != t.size or st.st_mtime_ns != t.mtime_ns:
                    src_errors.append("Il file sorgente è cambiato dopo il caricamento")
            except (OSError, UnsafePathError):
                src_errors.append("Il file sorgente non è più disponibile")
            state.append([t.id, t.rel_path, t.size, t.mtime_ns, t.current_tags, t.current_pictures, src_errors])
            for d in destinations:
                ext = EXT[d]
                ctx = _track_context(t, album, multidisc, prov.name if prov else "", ext)
                path, errors, warnings = render_output(cfgs[d].template, ctx, cfg, ext)
                errors = [*src_errors, *errors]
                item = PlanItem(t.id, album.id, d, t.rel_path, path, errors, warnings)  # type: ignore[arg-type]
                if path and not errors:
                    try:
                        resolve_inside(dest_root(settings, d), path)
                    except UnsafePathError as exc:
                        item.errors.append(f"Percorso di destinazione non sicuro: {exc}")
                if path:
                    seen.setdefault((d, _norm_key(path)), []).append(item)
                    existing = caches[d].lookup(path)
                    if existing is not None:
                        if caches[d].is_dir(existing):
                            item.errors.append("A destinazione esiste una cartella con questo nome")
                        else:
                            item.exists = True
                items.append(item)
        # cover.jpg per album folder (common parent of its track folders)
        for d in destinations:
            if not cfgs[d].cover_jpg:
                continue
            paths = [i.path for i in items if i.album_id == album.id and i.destination == d and i.path]
            folders = [posixpath.dirname(p) for p in paths]
            common = posixpath.commonpath(folders) if folders else ""
            ci = CoverItem(album.id, d, posixpath.join(common, "cover.jpg") if common else "")  # type: ignore[arg-type]
            if not common:
                ci.errors.append("Impossibile determinare la cartella dell'album per cover.jpg")
            else:
                ex = caches[d].lookup(ci.path)
                if ex is not None:
                    ci.exists = not caches[d].is_dir(ex)
                    if not ci.exists:
                        ci.errors.append("A destinazione esiste una cartella chiamata cover.jpg")
            covers.append(ci)

    # collisions (case-insensitive)
    for group in seen.values():
        if len(group) > 1:
            for it in group:
                others = [o.src_rel for o in group if o is not it]
                it.errors.append(
                    f"Stesso file di destinazione di {others[0]}" + (f" (+{len(others)-1})" if len(others) > 1 else "")
                )
    cover_seen: dict[tuple[str, str], list[CoverItem]] = {}
    for c in covers:
        if c.path:
            cover_seen.setdefault((c.destination, _norm_key(c.path)), []).append(c)
    track_keys = {(d, k) for (d, k) in seen}
    for (d, k), group in cover_seen.items():
        if len(group) > 1:
            for c in group:
                c.errors.append("cover.jpg: più album nella stessa cartella di destinazione")
        if (d, k) in track_keys:
            for c in group:
                c.errors.append("cover.jpg coincide con il file di una traccia")

    token = _digest(
        {
            "profile": [profile.id, profile.flac, profile.mp3],
            "enc": None
            if enc is None
            else [enc.id, enc.mode, enc.vbr_quality, enc.min_bitrate, enc.max_bitrate,
                  enc.bitrate, enc.crc, enc.id3_version, enc.id3v1],
            "repl": cfg.replacements,
            "dest": destinations,
            "albums": [a.id for a in albums],
            "tracks": state,
            "items": [[i.track_id, i.destination, i.path, i.exists, i.errors] for i in items],
            "covers": [[c.album_id, c.destination, c.path, c.exists, c.errors] for c in covers],
            "errors": plan_errors,
        }
    )
    return ExportPlan(
        profile.id,  # type: ignore[arg-type]
        profile.name,
        destinations,
        [a.id for a in albums],  # type: ignore[misc]
        items,
        covers,
        plan_errors,
        plan_warnings,
        token,
        album_names,
    )
