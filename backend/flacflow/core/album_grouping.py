"""Preview and apply workspace album grouping without touching the source."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

from sqlmodel import Session, col, select

from ..db.models import Album, Change, Changeset, ExportRun, Track, Workspace
from ..i18n import Msg
from ..settings import Settings
from . import general, overlay, sources
from . import tags as T
from .albums import track_order_key
from .paths import parent_rel
from .scan import find_cover_file, natural_key
from .summary import album_summary

Mode = Literal["folder", "tags"]


def _values(t: Track, tag: str) -> tuple[str, ...]:
    return tuple(sorted({unicodedata.normalize("NFC", v.strip()).casefold()
                         for v in T.get_values(t.current_tags, tag) if v.strip()}))


def _tag_groups(tracks: list[Track]) -> tuple[list[list[Track]], Msg | None]:
    by_title: dict[str, list[Track]] = defaultdict(list)
    for t in tracks:
        names = _values(t, "ALBUM")
        if len(names) != 1:
            return [], Msg("album_grouping.album_unclear")
        by_title[names[0]].append(t)

    groups: list[list[Track]] = []
    known_releases: set[str] = set()
    for title_tracks in by_title.values():
        by_release: dict[str, list[Track]] = defaultdict(list)
        for t in title_tracks:
            releases = _values(t, "MUSICBRAINZ_ALBUMID")
            if len(releases) > 1:
                return [], Msg("album_grouping.release_unclear")
            by_release[releases[0] if releases else ""].append(t)
        known = set(by_release) - {""}
        if known & known_releases or (len(known) > 1 and "" in by_release):
            return [], Msg("album_grouping.release_unclear")
        known_releases.update(known)
        releases = [title_tracks] if len(known) <= 1 else list(by_release.values())
        for release_tracks in releases:
            artist_groups = _artist_groups(release_tracks)
            if artist_groups is None or (known and len(artist_groups) > 1):
                return [], Msg("album_grouping.artist_unclear")
            groups.extend(artist_groups)
    return groups, None


def _artist_groups(tracks: list[Track]) -> list[list[Track]] | None:
    by_artist: dict[tuple[str, ...], list[Track]] = defaultdict(list)
    for t in tracks:
        by_artist[_values(t, "ALBUMARTIST")].append(t)
    compilation = any({"1", "true", "yes", "y"}.intersection(_values(t, "COMPILATION")) for t in tracks)
    if compilation:
        return [tracks] if len(set(by_artist) - {()}) <= 1 else None
    if () not in by_artist:
        return list(by_artist.values())
    fallback = {_values(t, "ARTIST") for t in by_artist[()]}
    # Missing album artists can only be filled by a single consistent track artist.
    candidates = (set(by_artist) - {()}) | fallback
    return [tracks] if len(candidates) == 1 and () not in candidates else None


def _physical_folder(t: Track) -> str:
    parent = parent_rel(t.rel_path)
    return parent_rel(parent) if t.disc_folder else parent


def _read_cover(settings: Settings, folder: str, tracks: list[Track], names: list[str]) -> str | None:
    discs = sorted({parent_rel(t.rel_path) for t in tracks if t.disc_folder}, key=natural_key)
    for candidate in (folder, *discs):
        try:
            path = sources.resolve_source(settings, candidate)
            files = sorted((p for p in path.iterdir() if not p.name.startswith(".") and p.is_file()),
                           key=lambda p: natural_key(p.name))
            if cover := find_cover_file(path, files, names):
                return sources.source_rel(settings, cover)
        except (OSError, ValueError):
            continue
    return None


def _origin_folders(session: Session, ws: Workspace, tracks: list[Track], albums: dict[int, Album]) -> dict[int, str]:
    # Before the first placement edit, the album row is the one created by the scan. Use it
    # even when a file was loaded through a symlink and the real file has a different parent.
    original: dict[int, int] = {}
    changes = select(Change.track_id, Change.before).join(Changeset).where(
        Changeset.workspace_id == ws.id, Changeset.kind == "album",
    ).order_by(col(Changeset.seq))
    for tid, before in session.exec(changes):
        if placement := before.get("album"):
            original.setdefault(tid, placement["album_id"])
    # Partial cleanup clears the placement history and can remove a now-empty scan album.
    cleaned = session.exec(select(ExportRun.id).where(
        ExportRun.workspace_id == ws.id, col(ExportRun.cleanup)["mode"].as_string().is_not(None),
    ).limit(1)).first() is not None
    return {
        t.id: _physical_folder(t) if cleaned else albums[original.get(t.id, t.album_id)].folder_rel
        for t in tracks
    }


@dataclass
class Group:
    source: Album
    tracks: list[Track]
    changed: bool
    provider: Album

    def view(self) -> dict[str, Any]:
        summary = album_summary(self.source, self.tracks)
        return {
            "name": summary["name"],
            "artist": summary["artist"],
            "tracks": [t.rel_path for t in self.tracks],
        }


@dataclass
class GroupingPlan:
    mode: Mode
    previous: int
    groups: list[Group]
    warnings: dict[str, Msg]
    token: str

    def view(self) -> dict[str, Any]:
        folders: dict[str, list[dict[str, Any]]] = defaultdict(list)
        affected = {g.source.folder_rel for g in self.groups if g.changed}
        for g in self.groups:
            if g.source.folder_rel in affected:
                folders[g.source.folder_rel].append(g.view())
        return {
            "mode": self.mode,
            "token": self.token,
            "before": self.previous,
            "after": len(self.groups),
            "changed": any(g.changed for g in self.groups),
            "folders": [{"path": folder, "groups": groups} for folder, groups in folders.items()],
            "warnings": [{"path": folder, "message": warning} for folder, warning in self.warnings.items()],
        }


def preview(session: Session, settings: Settings, ws: Workspace, mode: Mode) -> GroupingPlan:
    albums = {a.id: a for a in session.exec(select(Album).where(Album.workspace_id == ws.id).order_by(col(Album.id)))}
    tracks = list(session.exec(select(Track).where(Track.workspace_id == ws.id).order_by(col(Track.id))))
    origins = _origin_folders(session, ws, tracks, albums)
    by_origin: dict[str, list[Track]] = defaultdict(list)
    current: dict[int, set[int]] = defaultdict(set)
    sources_by_folder: dict[str, Album] = {}
    for album in albums.values():
        sources_by_folder.setdefault(album.folder_rel, album)
    for t in tracks:
        by_origin[origins[t.id]].append(t)
        current[t.album_id].add(t.id)

    groups: list[Group] = []
    warnings: dict[str, Msg] = {}
    for folder, members in by_origin.items():
        source = sources_by_folder.get(folder)
        if source is None:
            cover = _read_cover(settings, folder, members, general.get_cover_names(session))
            source = Album(workspace_id=ws.id, folder_rel=folder, position=albums[members[0].album_id].position,
                           cover_file=cover)
        if mode == "folder" or len(members) == 1:
            proposed = [members]
        else:
            proposed, warning = _tag_groups(members)
            if warning is not None:
                warnings[folder] = warning
                by_current: dict[int, list[Track]] = defaultdict(list)
                for t in members:
                    by_current[t.album_id].append(t)
                proposed = list(by_current.values())
        for group in proposed:
            ids = {t.id for t in group}
            same = current[group[0].album_id] == ids and albums[group[0].album_id].folder_rel == folder
            current_albums = {t.album_id: albums[t.album_id] for t in group}
            local = [a for a in current_albums.values() if a.folder_rel == folder]
            provider = local[0] if local and len({a.provider_id for a in local}) == 1 else source
            groups.append(Group(source, sorted(group, key=track_order_key), not same, provider))

    # The token covers placement, the tags used to name and sort the preview, and album metadata
    # inherited by new groups. Rebuild under the overlay lock when applying.
    state = [ws.id, ws.undo_cursor, mode,
             [[t.id, t.album_id, t.position, t.current_tags] for t in tracks],
             [[g.source.folder_rel, g.source.position, g.provider.provider_id, g.provider.provider_reason, g.source.cover_file,
               [t.id for t in g.tracks], g.changed] for g in groups]]
    token = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return GroupingPlan(mode, len(current), groups, warnings, token)


def apply(session: Session, ws: Workspace, plan: GroupingPlan) -> Changeset | None:
    """Apply a plan built under the same overlay lock. Keep old album rows for undo."""
    changes: list[overlay.TrackChange] = []
    for group in plan.groups:
        if not group.changed:
            continue
        src = group.source
        target = Album(workspace_id=ws.id, folder_rel=src.folder_rel, position=src.position,
                       provider_id=group.provider.provider_id, provider_reason=group.provider.provider_reason,
                       cover_file=src.cover_file)
        session.add(target)
        session.flush()
        for pos, t in enumerate(group.tracks):
            changes.append(overlay.TrackChange(
                t.id,
                {"album": {"album_id": t.album_id, "position": t.position}},
                {"album": {"album_id": target.id, "position": pos}},
            ))
    label = Msg("label.group_albums_by_folder" if plan.mode == "folder" else "label.group_albums_by_tags")
    return overlay.record_changeset(session, ws, label, changes, kind="album")
