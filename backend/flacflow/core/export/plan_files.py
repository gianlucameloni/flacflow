"""Plan album files in the folders chosen for the audio tracks."""

from __future__ import annotations

import contextlib
import posixpath
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...db.models import Album, Track
from ...i18n import Msg, error_msg
from ...settings import Settings
from .. import sources
from ..paths import UnsafePathError, resolve_inside
from ..template import SanitizeConfig
from . import checksums as cks
from . import extras as ex
from . import targets as portable
from .lrc import lrc_text
from .profiles import LRC_EXT, MANIFEST_NAME, PLAYLIST_EXT, DestinationConfig, FlacConfig

if TYPE_CHECKING:
    from .planner import ExportPlan, PlanItem, _OutputPaths


@dataclass
class CoverItem:
    album_id: int
    destination: str
    path: str
    errors: list[str] = field(default_factory=list)
    exists: bool = False
    # another destination writes this very cover.jpg (same folder): written once, by that one
    shared: bool = False
    artwork: dict[str, Any] | None = None

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
            "shared": self.shared,
            **({"artwork": self.artwork} if self.artwork is not None else {}),
        }


@dataclass
class ExtraItem:
    """A file copied next to the album (DESIGN 13.7)."""

    album_id: int
    destination: str
    src_rel: str  # identity of the source file
    src: Path | None
    size: int
    mtime_ns: int
    path: str  # relative to the destination base path
    errors: list[str] = field(default_factory=list)
    exists: bool = False
    notes: dict[str, str] | None = None

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "src_rel": self.src_rel,
            "size": self.size,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
        }


@dataclass
class ManifestItem:
    """``flacflow.json`` of one album folder (DESIGN 13.8). ``folder`` is relative to the base."""

    album_id: int
    destination: str
    folder: str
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
class PlaylistItem:
    """``<album>.m3u8`` of one album folder of a destination (DESIGN 13.11). ``folder`` is relative
    to the base path; the playlist lists only the tracks written under that folder."""

    album_id: int
    destination: str
    folder: str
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
class LrcItem:
    """``<track file stem>.lrc`` next to a track that has synced lyrics (DESIGN 18.1). The text is
    read from the track's ``SYNCEDLYRICS`` when the run starts (the plan digest covers the tags)."""

    track_id: int
    album_id: int
    destination: str
    path: str
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "errors": self.errors,
            "exists": self.exists,
        }


@dataclass
class ChecksumItem:
    """``<album folder>.ffp`` / ``.md5`` of one album folder of a destination (DESIGN 17.9)."""

    album_id: int
    destination: str
    folder: str  # relative to the base path
    path: str
    fmt: str  # ffp | md5
    errors: list[str] = field(default_factory=list)
    exists: bool = False

    def view(self) -> dict[str, Any]:
        return {
            "album_id": self.album_id,
            "destination": self.destination,
            "path": self.path,
            "fmt": self.fmt,
            "errors": self.errors,
            "exists": self.exists,
        }


def _split_cover_folders(folders: list[str]) -> list[str]:
    """cover.jpg targets for an album whose tracks have no common folder.

    Folders are grouped by their first segment (where a split usually starts, e.g. a differing
    artist folder); each group gets its common folder, unless that would climb more than one
    level above its shallowest folder (e.g. up to the artist folder), in which case every folder
    of the group gets its own cover.jpg.
    """
    groups: dict[str, list[str]] = {}
    for f in sorted(set(folders)):
        if f:
            groups.setdefault(f.split("/", 1)[0], []).append(f)
    out: list[str] = []
    for fs in groups.values():
        common = posixpath.commonpath(fs)
        min_depth = min(f.count("/") for f in fs)
        if common and common.count("/") >= min_depth - 1:
            out.append(common)
        else:
            out.extend(fs)
    return out


@dataclass
class AlbumFiles:
    plan: ExportPlan
    paths: _OutputPaths
    cfgs: dict[str, DestinationConfig]
    cfg: SanitizeConfig
    album: Album
    tracks: list[Track]
    active: list[str]
    items: list[PlanItem]

    def _folders(self, destination: str) -> list[str]:
        """Use one common folder or one per split. An empty path signals a missing folder."""
        folders = [posixpath.dirname(i.path) for i in self.items if i.destination == destination and i.path]
        common = posixpath.commonpath(folders) if folders else ""
        return [common] if common else _split_cover_folders(folders) or [""]

    def _reserve_named(self, item: ExtraItem | PlaylistItem | LrcItem | ChecksumItem, err: str | None) -> None:
        if err:
            item.errors.append(err)
        elif item.destination in self.plan.bases:
            try:
                resolve_inside(self.plan.bases[item.destination], item.path)
            except UnsafePathError as exc:
                item.errors.append(Msg("plan.unsafe_path", error=error_msg(exc)))
            self.paths.reserve(item)

    def covers(self, target_preview: portable.TargetPreview) -> None:
        for d in self.active:
            if not self.cfgs[d].cover_jpg:
                continue
            for folder in self._folders(d):
                ci = CoverItem(self.album.id, d, posixpath.join(folder, "cover.jpg") if folder else "")  # type: ignore[arg-type]
                if not folder:
                    ci.errors.append(Msg("plan.cover_folder_unknown"))
                elif d in self.plan.bases:
                    self.paths.reserve(ci)
                if not ci.errors and (self.cfgs[d].usb or self.cfgs[d].folder_cover):
                    try:
                        ci.artwork = target_preview.folder(self.album, self.tracks, self.cfgs[d])
                        if ci.artwork is None:
                            target_preview.record(d, ci.path, [Msg("plan.folder_missing")])
                    except portable.IMAGE_ERRORS:
                        ci.errors.append(Msg("plan.usb_invalid"))
                self.plan.covers.append(ci)

    def extras(self, settings: Settings) -> None:
        # extra files and manifest next to the FLAC album (DESIGN 13.7, 13.8)
        fcfg = self.cfgs["flac"]
        assert isinstance(fcfg, FlacConfig)
        if "flac" in self.active and (fcfg.extra_ext_set() or fcfg.manifest or self.album.liner_notes):
            skip_files: list[Path] = []
            if fcfg.cover_jpg and self.album.cover_file:  # already the folder cover.jpg's fallback
                with contextlib.suppress(UnsafePathError, OSError):
                    skip_files.append(sources.resolve_source(settings, self.album.cover_file))
            found, warns = ex.collect(settings, self.album, self.tracks, fcfg.extra_ext_set(), skip_files)
            self.plan.warnings.extend(Msg("plan.album_prefix", album=self.plan.albums[self.album.id], warning=w) for w in warns)  # type: ignore[index]

            if notes := self.album.liner_notes:
                found.append(ex.SourceExtra("liner-notes.txt", None, "", len(notes["text"].encode()), 0, notes))
            for folder in self._folders("flac"):
                if not folder:
                    if found:
                        self.plan.extras.append(ExtraItem(
                            self.album.id, "flac", found[0].src_rel, found[0].src, found[0].size,  # type: ignore[arg-type]
                            found[0].mtime_ns, "",
                            [Msg("plan.extras_folder_unknown")],
                        ))
                    if fcfg.manifest:
                        self.plan.manifests.append(ManifestItem(
                            self.album.id, "flac", "", "",  # type: ignore[arg-type]
                            [Msg("plan.manifest_folder_unknown")],
                        ))
                    continue
                for x in found:
                    rel, err = ex.dest_name(x.sub, self.cfg)
                    it = ExtraItem(
                        self.album.id, "flac", x.src_rel, x.src, x.size, x.mtime_ns,  # type: ignore[arg-type]
                        posixpath.join(folder, rel) if rel else "", notes=x.notes,
                    )
                    self._reserve_named(it, err)
                    self.plan.extras.append(it)
                if fcfg.manifest:
                    mi = ManifestItem(
                        self.album.id, "flac", folder, posixpath.join(folder, MANIFEST_NAME)  # type: ignore[arg-type]
                    )
                    if "flac" in self.plan.bases:
                        self.paths.reserve(mi)
                    self.plan.manifests.append(mi)

    def playlists(self, aname: str) -> None:
        # playlists: one <album>.m3u8 per album folder (group) of every destination that asks
        shared_first: dict[tuple[str, str], str] = {}  # (base, folder) -> first destination there
        for d in self.active:
            if not getattr(self.cfgs[d], "playlist", False) or d not in self.plan.bases:
                continue
            for folder in self._folders(d):
                if not folder:
                    self.plan.playlists.append(PlaylistItem(
                        self.album.id, d, "", "",  # type: ignore[arg-type]
                        [Msg("plan.playlist_folder_unknown")],
                    ))
                    continue
                key = (str(self.plan.bases[d]), folder)
                # two destinations writing into the same folder: the first keeps the plain name,
                # the others get their label (the playlists list different files)
                first = shared_first.setdefault(key, d)
                fname = f"{aname}.{PLAYLIST_EXT}" if first == d else f"{aname} ({self.plan.labels[d]}).{PLAYLIST_EXT}"
                rel, err = ex.dest_name(fname, self.cfg)
                pi = PlaylistItem(
                    self.album.id, d, folder, posixpath.join(folder, rel) if rel else "",  # type: ignore[arg-type]
                )
                self._reserve_named(pi, err)
                self.plan.playlists.append(pi)

    def lyrics(self) -> None:
        # lyrics: <track stem>.lrc beside every written track that has synced lyrics (DESIGN 18.1)
        synced = {t.id: lrc_text(t.current_tags) for t in self.tracks}
        for d in self.active:
            if not getattr(self.cfgs[d], "lrc", False) or d not in self.plan.bases:
                continue
            for it in self.items:
                if it.destination != d or not it.path or not synced.get(it.track_id):
                    continue
                stem = posixpath.splitext(posixpath.basename(it.path))[0]
                rel, err = ex.dest_name(f"{stem}.{LRC_EXT}", self.cfg)
                li = LrcItem(
                    it.track_id, self.album.id, d,  # type: ignore[arg-type]
                    posixpath.join(posixpath.dirname(it.path), rel) if rel else "",
                )
                self._reserve_named(li, err)
                self.plan.lrcs.append(li)

    def checksums(self) -> None:
        # checksum files: .ffp / .md5 per album folder of the FLAC destinations that ask (DESIGN 17.9)
        ck_first: dict[tuple[str, str, str], str] = {}
        for d in self.active:
            kinds = cks.wanted(getattr(self.cfgs[d], "checksums", "none"))
            if not kinds or d not in self.plan.bases:
                continue
            for folder in self._folders(d):
                for kind in kinds:
                    if not folder:
                        self.plan.checksums.append(ChecksumItem(
                            self.album.id, d, "", "", kind,  # type: ignore[arg-type]
                            [Msg("plan.checksum_folder_unknown")],
                        ))
                        continue
                    key = (str(self.plan.bases[d]), folder, kind)
                    first = ck_first.setdefault(key, d)  # two destinations in one folder: label the 2nd
                    stem = posixpath.basename(folder)
                    fname = f"{stem}.{kind}" if first == d else f"{stem} ({self.plan.labels[d]}).{kind}"
                    rel, err = ex.dest_name(fname, self.cfg)
                    ci = ChecksumItem(self.album.id, d, folder, posixpath.join(folder, rel) if rel else "", kind)  # type: ignore[arg-type]
                    self._reserve_named(ci, err)
                    self.plan.checksums.append(ci)
