"""Browse and maintain the persistent local music index."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from itertools import batched
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

import mutagen
from anyio import from_thread
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, Response
from PIL import Image
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from ..core import (
    cover_search,
    lastfm_suggestions,
    library,
    library_browse,
    library_discovery,
    library_editions,
    library_matches,
    library_media,
    library_playlist,
    lossy,
    overlay,
    purchase_compare,
    purchase_import,
)
from ..core.audio_window import WINDOW_SECONDS, read_audio_window
from ..core.jobslot import JOB_SLOT
from ..core.online import similar
from ..core.reviews import Review
from ..core.tags import Tags
from ..core.workspace import WorkspaceManager
from ..db.models import Album, LibraryAlbum, LibraryFolder, LibraryTrack
from ..i18n import LocalizedError, fail
from ..settings import Settings
from .analysis_routes import _range_ok
from .deps import get_manager, get_session, get_settings_dep
from .library_listening_routes import listener
from .review_routes import launch

router = APIRouter(prefix="/api/library")


def index_dep(request: Request) -> library.LibraryIndex:
    return request.app.state.library


@router.get("/discovery")
def discovery(
    preferred_format: library_browse.PlaybackFormat = "FLAC", offset: int = Query(0, ge=0),
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict:
    return library_discovery.home(session, library.Access(settings), offset, preferred_format)


@router.get("/folders")
def list_folders(session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep)) -> list[dict[str, Any]]:
    access = library.Access(settings)
    folders = session.exec(select(LibraryFolder).order_by(col(LibraryFolder.path)))
    return [library.folder_view(session, folder, access) for folder in folders]


@router.get("/folders/artists")
def folder_artists(session: Session = Depends(get_session)) -> dict[str, Any]:
    return library.artist_counts(session)


class FolderRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


@router.post("/folders", status_code=202)
def add_folder(body: FolderRequest, index: library.LibraryIndex = Depends(index_dep)) -> dict[str, Any]:
    try:
        return index.start(body.path)
    except library.LibraryError as exc:
        raise fail(exc.status, exc.msg) from exc


@router.post("/folders/{folder_id}/refresh", status_code=202)
def refresh_folder(folder_id: int, index: library.LibraryIndex = Depends(index_dep)) -> dict[str, Any]:
    try:
        return index.start(folder_id=folder_id)
    except library.LibraryError as exc:
        raise fail(exc.status, exc.msg) from exc


@router.delete("/folders/{folder_id}", status_code=204)
def remove_folder(folder_id: int, index: library.LibraryIndex = Depends(index_dep)) -> Response:
    try:
        index.remove(folder_id)
    except library.LibraryError as exc:
        raise fail(exc.status, exc.msg) from exc
    return Response(status_code=204)


class MissingSelection(BaseModel):
    scope: Literal["albums", "tracks"]
    ids: list[int] = Field(min_length=1)
    token: str | None = None


@router.post("/missing")
def missing_selection(body: MissingSelection, index: library.LibraryIndex = Depends(index_dep)) -> dict[str, Any]:
    try:
        return index.missing(body.ids, body.scope == "albums", body.token)
    except library.LibraryError as exc:
        raise fail(exc.status, exc.msg) from exc


@router.get("/scan")
def scan_state(index: library.LibraryIndex = Depends(index_dep)) -> dict[str, Any]:
    return index.state()


@router.post("/scan/cancel")
def cancel_scan(index: library.LibraryIndex = Depends(index_dep)) -> dict[str, Any]:
    return index.cancel()


@router.get("/albums")
def list_albums(
    query: Annotated[library_browse.Page, Query()],
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    return library_browse.albums(session, library.Access(settings), query)


@router.get("/tracks")
def list_tracks(
    query: Annotated[library_browse.Page, Query()],
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    return library_browse.tracks(session, library.Access(settings), query)


@router.get("/statistics")
def statistics(request: Request, session: Session = Depends(get_session)) -> dict:
    return request.app.state.library_stats.get(session)


@router.get("/genres")
def list_genres(session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    return library_browse.genre_spellings(session)


@router.get("/facets")
def list_facets(query: Annotated[library_browse.Browse, Query()], session: Session = Depends(get_session)) -> dict[str, Any]:
    return library_browse.facet_choices(session, query.preferred_format)


@router.get("/artists/{role}")
def list_artists(
    role: library_browse.ArtistRole, query: Annotated[library_browse.GroupPage, Query()],
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return library_browse.browse_values(session, role, query)


@router.get("/tags/{field}")
def list_tag_values(
    field: library_browse.TagField, query: Annotated[library_browse.GroupPage, Query()],
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return library_browse.browse_values(session, field, query)


@router.get("/directories")
def list_directories(
    query: Annotated[library_browse.Browse, Query()], session: Session = Depends(get_session),
) -> dict[str, Any]:
    return library_browse.browse_folders(session, query)


@router.post("/queue")
def read_queue(
    query: library_browse.Queue, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    return library_browse.queue(session, library.Access(settings), query)


def _album_rows(session: Session, album_id: int) -> tuple[LibraryAlbum, LibraryFolder]:
    rows = session.exec(select(LibraryAlbum, LibraryFolder).join(LibraryFolder).where(LibraryAlbum.id == album_id)).first()
    if rows is None:
        raise fail(404, "library.not_found")
    return rows[0], rows[1]


def _track_source(session: Session, access: library.Access, track_id: int) -> tuple[LibraryTrack, Path, Path | None]:
    rows = session.exec(
        select(LibraryTrack, LibraryFolder).join(LibraryAlbum, col(LibraryAlbum.id) == col(LibraryTrack.album_id))
        .join(LibraryFolder, col(LibraryFolder.id) == col(LibraryAlbum.folder_id)).where(LibraryTrack.id == track_id)
    ).first()
    if rows is None:
        raise fail(404, "library.not_found")
    track, folder = rows
    root = access.indexed_root(folder)
    src = access.file(root, track.path, track.signature)
    if src is None:
        raise fail(404, "library.track_unavailable")
    return track, src, root


@router.get("/albums/{album_id}")
def get_album(
    album_id: int, query: Annotated[library_browse.Browse, Query()],
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    album, folder = _album_rows(session, album_id)
    return library_browse.detail(session, library.Access(settings), album, folder, query)


@router.get("/albums/{album_id}/metadata")
def album_metadata(
    album_id: int, response: Response, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    album, folder = _album_rows(session, album_id)
    response.headers["Cache-Control"] = "no-store"
    return library_browse.album_metadata(session, library.Access(settings), album, folder)


@router.get("/albums/{album_id}/cover")
def cover(
    album_id: int, size: int = Query(320, ge=24, le=1024),
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> Response:
    album, folder = _album_rows(session, album_id)
    access = library.Access(settings)
    root = access.indexed_root(folder)
    data = None
    if album.cover_path and (path := access.file(root, album.cover_path)) is not None:
        with contextlib.suppress(OSError, ValueError, Image.DecompressionBombError):
            data = library_media.folder_cover(path, size)
    if data is None and album.cover_audio:
        track = session.exec(select(LibraryTrack).where(
            LibraryTrack.album_id == album_id, LibraryTrack.path == album.cover_audio,
        )).first()
        if track is not None and (path := access.file(root, track.path, track.signature)) is not None:
            with contextlib.suppress(OSError, ValueError, mutagen.MutagenError, Image.DecompressionBombError):
                data = library_media.embedded_cover(path, size)
    if data is None:
        raise fail(404, "library.cover_unavailable")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-cache"})


@router.get("/tracks/{track_id}/audio")
def track_audio(
    track_id: int, request: Request,
    window_start: float | None = Query(None, ge=0, le=172800), window_rate: int = Query(48000, ge=8000, le=192000),
    window_length: float = Query(WINDOW_SECONDS, ge=0.1, le=WINDOW_SECONDS),
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> Response:
    track, src, _ = _track_source(session, library.Access(settings), track_id)
    if window_start is not None:
        return read_audio_window(
            src, window_start, window_rate, channels=track.channels or 2, gate=request.app.state.gate, length=window_length,
        )
    if (rng := request.headers.get("range")) and not _range_ok(rng, track.size):
        return Response(status_code=416, headers={"Content-Range": f"bytes */{track.size}"})
    return FileResponse(src, media_type=library_media.AUDIO_MIME[src.suffix.lower()],
                        headers={"Cache-Control": "private, no-cache"})


@router.get("/tracks/{track_id}/lyrics")
def track_lyrics(
    track_id: int, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, str | None]:
    access = library.Access(settings)
    _, src, root = _track_source(session, access, track_id)
    return library_media.read_lyrics(src, access.file(root, str(src.with_suffix(".lrc"))))


@router.get("/tracks/{track_id}/replaygain")
def track_replaygain(
    track_id: int, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> Tags:
    _, src, _ = _track_source(session, library.Access(settings), track_id)
    return library_media.read_replaygain(src)


class PurchaseChoice(BaseModel):
    action: Literal["skip", "both", "clear", "review"]
    token: str
    suffix: str = Field("", max_length=60)
    pairs: dict[int, int | None] = Field(default_factory=dict)


@router.post("/discard-choice/{aid}")
def discard_choice(aid: int, choice: PurchaseChoice, session: Session = Depends(get_session),
                   manager: WorkspaceManager = Depends(get_manager)) -> dict:
    with overlay.mutation(session):
        ws = manager.current(session)
        album = session.get(Album, aid)
        if (not ws or ws.status != "loaded" or not album or album.workspace_id != ws.id
                or choice.action != "clear" or (album.purchase_choice or {}).get("token") != choice.token):
            raise fail(409, "purchase.stale")
        album.purchase_choice = None
        session.add(album)
        session.commit()
        return {}


@router.get("/compare-editions/{first}/{second}")
def compare_editions(first: int, second: int, session: Session = Depends(get_session),
                     settings: Settings = Depends(get_settings_dep)) -> dict[str, Any]:
    return purchase_compare.compare_editions(session, settings, first, second)


@router.get("/matches/{aid}/{other_id}")
def compare_purchase(aid: int, other_id: int, session: Session = Depends(get_session),
                     manager: WorkspaceManager = Depends(get_manager),
                     settings: Settings = Depends(get_settings_dep)) -> dict[str, Any]:
    ws = manager.current(session)
    album = session.get(Album, aid)
    if not ws or ws.status != "loaded" or not album or album.workspace_id != ws.id:
        raise fail(409, "purchase.stale")
    return purchase_compare.compare(session, settings, album, other_id, details=True)


@router.post("/matches/{aid}/{other_id}")
def choose_purchase(aid: int, other_id: int, choice: PurchaseChoice,
                     session: Session = Depends(get_session), manager: WorkspaceManager = Depends(get_manager),
                     settings: Settings = Depends(get_settings_dep)) -> dict[str, Any]:
    with overlay.mutation(session):
        ws = manager.current(session)
        album = session.get(Album, aid)
        if not ws or ws.status != "loaded" or not album or album.workspace_id != ws.id:
            raise fail(409, "purchase.stale")
        result = purchase_compare.compare(session, settings, album, other_id)
        if choice.token != result["token"] or not result["available"]:
            raise fail(409, "purchase.stale")
        targets = [v for v in choice.pairs.values() if v is not None]
        if (len(set(targets)) != len(targets) or not set(targets) <= {t["id"] for t in result["right"]}
                or set(choice.pairs) != {t["id"] for t in result["left"]}):
            raise fail(409, "purchase.stale")
        if choice.action == "both" and (not choice.suffix.strip() or any(
                c in choice.suffix for c in ("/", chr(92), "..", chr(0)))):
            raise fail(422, "purchase.suffix")
        saved = None if choice.action == "clear" else {**choice.model_dump(), "library_id": other_id}
        album.purchase_choice = saved
        session.add(album)
        session.commit()
        return {**result, "choice": saved}


class AddPurchase(BaseModel):
    comparison: str
    pairs: dict[int, int | None]
    token: str | None = None
    selected: list[int] = Field(default_factory=list)
    same_edition: bool = False
    operation: Literal["add", "replace"] = "add"
    audio: bool = False
    tags: bool = False
    cover: bool = False
    confirm_replace: bool = False
    keep_tags: list[str] = Field(default_factory=list, max_length=1024)


@router.post("/matches/{aid}/{other_id}/add")
def add_purchase(aid: int, other_id: int, body: AddPurchase, request: Request,
                 session: Session = Depends(get_session), manager: WorkspaceManager = Depends(get_manager),
                 settings: Settings = Depends(get_settings_dep)) -> dict[str, Any]:
    state = request.app.state
    with JOB_SLOT, overlay.mutation(session):
        ws = manager.current(session)
        album = session.get(Album, aid)
        if not ws or ws.status != "loaded" or not album or album.workspace_id != ws.id:
            raise fail(409, "purchase.stale")
        if (state.exporter.is_running() or state.cleanup.is_running() or state.restructure.is_running()
                or state.player_copy.is_running() or state.automatic.is_active()
                or state.library.state()["status"] == "running"):
            raise fail(409, "workspace.switch_busy")
        try:
            if body.operation == "replace":
                flags = (body.audio, body.tags, body.cover, frozenset(body.keep_tags))
                plan, changes = purchase_import.replacement_plan(
                    session, settings, ws, album, other_id, body.pairs, body.comparison, *flags)
                if body.token is None:
                    return plan
                if body.token != plan["token"] or not body.same_edition or not body.confirm_replace:
                    raise fail(409, "purchase.stale")
                try:
                    batch = purchase_import.replace_selected(session, settings, plan, changes, body.selected, *flags)
                finally:
                    state.library.after_export({"flac": [str(p.parent) for _, p, _ in changes]})
                state.dest_check.start_default(force=True)
                return {**plan, "batch": batch}
            plan, items = purchase_import.plan(session, settings, ws, album, other_id, body.pairs, body.comparison)
            if body.token is None:
                return plan
            if body.token != plan["token"] or not body.same_edition:
                raise fail(409, "purchase.stale")
            try:
                batch = purchase_import.apply(session, settings, items, body.selected)
            finally:
                state.library.after_export({"flac": [plan["target"]]})
            state.dest_check.start_default(force=True)
            return {**plan, "batch": batch}
        except (OSError, ValueError, LocalizedError, mutagen.MutagenError, lossy.LossyError) as exc:
            raise fail(409, "purchase.verify") from exc


@router.get("/matches")
def get_matches(
    session: Session = Depends(get_session), manager: WorkspaceManager = Depends(get_manager),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    return library_matches.matches(session, library.Access(settings), manager.current(session))


def _suggest(request: Request, find: Callable[[str], Any], settings: Settings) -> Any:
    def check() -> None:
        if from_thread.run(request.is_disconnected):
            raise fail(499, "library.similar_unavailable")

    try:
        with similar.while_connected(check):
            return find(cover_search.user_agent(settings.version))
    except (OSError, ValueError) as exc:
        raise fail(503, "library.similar_unavailable") from exc


@router.post("/albums/{album_id}/similar")
def similar_albums(
    request: Request,
    album_id: int, use_lastfm: bool = False, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    album, _ = _album_rows(session, album_id)
    seed = library_browse.album_seed(session, album)
    source = lastfm_suggestions.source(session, settings.version) if use_lastfm else None
    result = _suggest(request, lambda ua: similar.albums(**seed, ua=ua, lastfm=source), settings)
    library_browse.attach_local_albums(session, result["items"])
    return result


class SimilarArtists(BaseModel):
    artist: str = Field(min_length=1, max_length=500)


@router.post("/artists/similar")
def similar_artists(
    request: Request,
    body: SimilarArtists, use_lastfm: bool = False, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    seed = library_browse.artist_seed(session, body.artist)
    if seed is None:
        raise fail(404, "library.not_found")
    source = lastfm_suggestions.source(session, settings.version) if use_lastfm else None
    result = _suggest(request, lambda ua: similar.artists(**seed, ua=ua, lastfm=source), settings)
    library_browse.attach_local_albums(session, result["items"])
    return result


@router.get("/similar/{kind}/{mbid}/links")
def similar_links(
    request: Request,
    kind: similar.Kind, mbid: UUID, country: Literal["us", "it"] = "us", settings: Settings = Depends(get_settings_dep),
) -> dict[str, str]:
    return _suggest(request, lambda ua: similar.links(kind, str(mbid), country, ua), settings)


@router.get("/similar/{kind}/links")
def similar_named_links(
    request: Request,
    kind: similar.Kind, artist: Annotated[str, Query(min_length=1, max_length=500)],
    album: Annotated[str, Query(max_length=500)] = "", mbid: UUID | None = None, country: Literal["us", "it"] = "us",
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, str]:
    return _suggest(request, lambda ua: similar.named_links(kind, str(mbid) if mbid else None, artist, album, country, ua), settings)


@router.get("/inspection")
def inspect_index(
    cursor: int = Query(0, ge=0), session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    return library_browse.inspect_index(session, library.Access(settings), cursor)


@router.post("/inspection", status_code=202)
def inspect_all(request: Request) -> dict:
    state = request.app.state
    job = Review("library", None, {})

    def scan() -> None:
        library_browse.inspect_all(state.engine, library.Access(state.settings), job)

    return launch(state.reviews, job, scan).summary()


class PlaylistTracks(BaseModel):
    track_ids: list[Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]] = Field(min_length=1, max_length=5000)


@router.post("/tracks/availability")
def track_availability(
    body: PlaylistTracks, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[int, library_playlist.Availability]:
    entries = library_playlist.resolve(session, library.Access(settings), body.track_ids)
    return {track_id: entry.status for track_id, entry in entries.items()}


@router.post("/playlists/m3u8")
def playlist_m3u8(
    body: PlaylistTracks, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, str | int]:
    entries = library_playlist.resolve(session, library.Access(settings), body.track_ids)
    contents, skipped = library_playlist.m3u8(body.track_ids, entries)
    return {"contents": contents, "skipped": skipped}

class LargePlaylist(BaseModel):
    track_ids: list[Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]] = Field(min_length=1, max_length=50000)


@router.post("/playlists/build")
def build_playlist(
    body: LargePlaylist, session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict[str, str | int]:
    # Preserve repetitions and order without retaining every track and its tags in RAM.
    access = library.Access(settings)
    lines = ["#EXTM3U\n"]
    skipped = 0
    for group in batched(body.track_ids, 1000):
        ids = list(group)
        contents, missing = library_playlist.m3u8(ids, library_playlist.resolve(session, access, ids))
        lines.append(contents.removeprefix("#EXTM3U\n"))
        skipped += missing
    return {"contents": "".join(lines), "skipped": skipped}



class EditionDecision(BaseModel):
    formats: list[int] | None = Field(None, max_length=6)
    other_formats: list[int] | None = Field(None, max_length=6)
    action: Literal["edition", "quality", "separate", "reject", "restore", "prefer", "clear"]
    other: int = Field(gt=0)


@router.get("/albums/{album_id}/editions")
def edition_options(
    album_id: int, response: Response, profile: int = Depends(listener),
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings_dep),
) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    album, _ = _album_rows(session, album_id)
    return library_editions.describe(session, library.Access(settings), album, profile)


@router.post("/albums/{album_id}/editions")
def edition_choice(
    album_id: int, body: EditionDecision, profile: int = Depends(listener),
    session: Session = Depends(get_session),
) -> dict:
    library_editions.choose(session, album_id, body.other, body.action, profile,
                            formats=body.formats, other_formats=body.other_formats)
    return {"ok": True}
