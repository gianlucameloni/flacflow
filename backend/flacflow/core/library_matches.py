"""Compare current workspace data against the persisted local index without scanning it."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import (
    AlbumRelease,
    LibraryAlbum,
    LibraryEvidence,
    LibraryFolder,
    LibraryTrack,
    Track,
    Workspace,
)
from . import external_ids, publication_view, recordings
from . import tags as T
from .editions import family_key, split_title
from .library import Access, album_view, common, metadata_key
from .library_media import audio_key, musicbrainz_id
from .versions import normalized

_MATCH_LIMIT = 12
def _chunks[TItem](rows: Sequence[TItem]) -> Iterator[Sequence[TItem]]:
    for i in range(0, len(rows), 500):
        yield rows[i:i + 500]


def _metadata_tracks(rows: list[tuple[str | None, int | None, int | None]]) -> Counter[tuple[str, int, int | None]]:
    return Counter((normalized(title), disc or 1, track) for title, disc, track in rows if normalized(title))


def _identity(rows: list[Track], selection: str | None) -> tuple[str | None, str | None, str | None]:
    values = [t.current_tags for t in rows]
    selected = musicbrainz_id(selection.removeprefix("musicbrainz:")) if selection and selection.startswith("musicbrainz:") else None
    release = musicbrainz_id(common([T.get_first(v, "MUSICBRAINZ_ALBUMID") for v in values])) or selected
    group = musicbrainz_id(common([T.get_first(v, "MUSICBRAINZ_RELEASEGROUPID") for v in values]))
    artist = common([T.get_first(v, "ALBUMARTIST") or T.get_first(v, "ARTIST") for v in values])
    return release, group, metadata_key(artist, common([T.get_first(v, "ALBUM") for v in values]))


def _codes(tags: list[dict]) -> Counter:
    codes = Counter()
    for values in tags:
        ids, invalid = recordings.identifiers(values)
        if not invalid and "ISRC" in ids:
            codes[ids["ISRC"]] += 1
    return codes


def matches(session: Session, access: Access, ws: Workspace | None) -> dict[str, Any]:
    out: dict[str, Any] = {"workspace_id": ws.id if ws else None, "albums": {}}
    if ws is None or ws.status != "loaded":
        return out
    tracks: dict[int, list[Track]] = defaultdict(list)
    for row in session.exec(select(Track).where(Track.workspace_id == ws.id)):
        tracks[row.album_id].append(row)
    if not tracks:
        return out
    selected = {row.album_id: row.release for row in session.exec(
        select(AlbumRelease).where(AlbumRelease.workspace_id == ws.id)
    )}
    evidence: dict[str, dict[str, set[int]]] = {k: defaultdict(set) for k in ("external", "audio", "release", "group", "tags", "family", "barcode_key", "discogs_id")}
    workspace_audio: dict[int, Counter[str]] = {}
    editions = {}
    publications = {}
    codes = {}
    for aid, rows in tracks.items():
        artist = common([T.get_first(t.current_tags, "ALBUMARTIST") or T.get_first(t.current_tags, "ARTIST") for t in rows])
        title = common([T.get_first(t.current_tags, "ALBUM") for t in rows])
        values = [external_ids.from_track(t) for t in rows]
        for key in external_ids.keys(values):
            evidence["external"][key].add(aid)
        codes[aid] = _codes(values)
        publications[aid] = publication_view.summary(values)
        editions[aid] = publications[aid].get("EDITION", {}).get("value") or split_title(title or "")[1]
        for kind, code in publication_view.identifiers(values).items():
            if code:
                evidence[kind][code].add(aid)
        if family := family_key(artist, title):
            evidence["family"][family].add(aid)
        release, group, tags = _identity(rows, selected.get(aid))
        for k, key in (("release", release), ("group", group), ("tags", tags)):
            if key:
                evidence[k][key].add(aid)
        audio = Counter(key for t in rows if not t.lossy and (key := audio_key(t.audio_md5, t.sample_rate, t.bit_depth, t.channels)))
        workspace_audio[aid] = audio
        for key in audio:
            evidence["audio"][key].add(aid)

    candidates: dict[int, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
    for basis, keys in evidence.items():
        for batch in _chunks(list(keys)):
            if basis == "external":
                query = select(LibraryEvidence.album_id, LibraryEvidence.value).where(col(LibraryEvidence.value).in_(batch))
            elif basis == "audio":
                query = select(LibraryTrack.album_id, LibraryTrack.audio_key).distinct().where(col(LibraryTrack.audio_key).in_(batch))
            else:
                column = {"barcode_key": col(LibraryAlbum.barcode_key), "discogs_id": col(LibraryAlbum.discogs_id),
                          "release": col(LibraryAlbum.release_id), "group": col(LibraryAlbum.release_group_id),
                          "family": col(LibraryAlbum.family_key), "tags": col(LibraryAlbum.metadata_key)}[basis]
                query = select(LibraryAlbum.id, column).where(column.in_(batch))
            for library_id, key in session.exec(query):
                for aid in keys[key]:
                    candidates[library_id][aid].add("family" if basis == "external" and key.startswith("family:") else basis)

    roots: dict[int, Path | None] = {}
    results: dict[int, list[dict[str, Any]]] = defaultdict(list)
    workspace_titles = {aid: _metadata_tracks([
        (T.get_first(t.current_tags, "TITLE"), T.leading_int(T.get_first(t.current_tags, "DISCNUMBER")) or t.suggested_disc,
         T.leading_int(T.get_first(t.current_tags, "TRACKNUMBER"))) for t in rows
    ]) for aid, rows in tracks.items()}
    for batch in _chunks(list(candidates)):
        albums = session.exec(select(LibraryAlbum, LibraryFolder).join(LibraryFolder).where(col(LibraryAlbum.id).in_(batch)))
        details: dict[int, list[LibraryTrack]] = defaultdict(list)
        for track in session.exec(select(LibraryTrack).where(col(LibraryTrack.album_id).in_(batch))):
            details[track.album_id].append(track)
        for album, folder in albums:
            if folder.id not in roots:
                roots[folder.id] = access.indexed_root(folder)
            valid = [t for t in details[album.id] if access.file(roots[folder.id], t.path, t.signature)]
            view = album_view(album, folder, bool(valid))
            local_audio = Counter(t.audio_key for t in valid if t.audio_key)
            local_titles = _metadata_tracks([(t.title, t.disc, t.track) for t in valid])
            local_codes = _codes([t.album_tags for t in valid])
            existing = publication_view.summary([t.album_tags for t in details[album.id]])
            for aid, basis in candidates[album.id].items():
                n = sum((workspace_audio[aid] & local_audio).values()) if "audio" in basis else 0
                if n:
                    kind = "audio"
                elif basis - {"audio"}:
                    kind = "release" if "release" in basis else "metadata"
                    n = sum((workspace_titles[aid] & local_titles).values())
                else:
                    continue
                count = len(tracks[aid])
                local = {(t.bit_depth, t.sample_rate) for t in details[album.id] if t.sample_rate and t.bit_depth}
                incoming = {(t.bit_depth, t.sample_rate) for t in tracks[aid] if t.sample_rate and t.bit_depth and not t.lossy}
                edition = album.edition_tag or split_title(album.title)[1]
                results[aid].append({"album": view, "basis": sorted(basis),
                                     "isrc_common": sum(n == 1 and local_codes[k] == 1 for k, n in codes[aid].items()),
                                     "isrc_incoming": codes[aid].total(), "isrc_existing": local_codes.total(),
                                     "publication_differences": publication_view.differences(publications[aid], existing),
                                     "edition_unspecified": bool(edition) != bool(editions[aid]),
                                     "different_edition": normalized(edition) != normalized(editions[aid]),
                                     "resolution": sorted(local), "incoming_resolution": sorted(incoming),
                                     "different_resolution": bool(local and incoming and local != incoming),
                                     "kind": kind, "matched_tracks": n,
                                     "partial": n != count or n != album.track_count,
                                     "workspace_tracks": count, "library_tracks": album.track_count})
    rank = {"audio": 0, "release": 1, "metadata": 2}
    out["albums"] = {
        str(aid): sorted(rows, key=lambda x: (not x["album"]["available"], rank[x["kind"]], x["partial"],
                                            -x["matched_tracks"], x["album"]["folder"]))[:_MATCH_LIMIT]
        for aid, rows in results.items()
    }
    return out
