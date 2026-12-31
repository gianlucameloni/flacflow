"""On-demand comparison of one purchase with a permitted indexed album."""
import hashlib
import json
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, AlbumRelease, LibraryAlbum, LibraryFolder, LibraryTrack, Track
from ..i18n import fail
from ..settings import Settings
from . import external_ids, publication_view, recordings, sources, summary, track_comparison
from . import tags as T
from .library import Access
from .library_matches import _identity
from .library_media import audio_key
from .versions import normalized


def _extras(dirs: set[Path]) -> list[str]:
    names = set()
    for folder in dirs:
        try:
            for file in folder.iterdir():
                if (not file.name.startswith(".") and not file.is_symlink() and file.is_file()
                        and file.suffix.lower() in {".pdf", ".log", ".cue", ".txt", ".jpg", ".jpeg", ".png"}):
                    names.add(file.name)
        except OSError:
            continue
    return sorted(names)


def compare(session: Session, settings: Settings, album: Album, other_id: int, *, details: bool = False) -> dict[str, Any]:
    other = session.get(LibraryAlbum, other_id)
    folder = session.get(LibraryFolder, other.folder_id) if other else None
    if not other or not folder:
        raise fail(409, "purchase.stale")
    access = Access(settings)
    root = access.indexed_root(folder)
    incoming = list(session.exec(select(Track).where(Track.album_id == album.id).order_by(col(Track.position))))
    indexed = sorted(session.exec(select(LibraryTrack).where(LibraryTrack.album_id == other.id)),
                     key=lambda t: (t.disc or 1, t.track or 0, t.path))
    selected = session.exec(select(AlbumRelease).where(AlbumRelease.album_id == album.id)).first()
    release = _identity(incoming, selected.release if selected else None)[0]
    identity = "unknown" if not release or not other.release_id else "same" if release == other.release_id else "different"
    a_dirs: set[Path] = set()
    b_dirs: set[Path] = set()
    left, right = [], []
    signatures = []
    for row in incoming:
        ok = False
        try:
            path = sources.resolve_source(settings, row.rel_path)
            stat = path.stat()
            ok = stat.st_size == row.size and stat.st_mtime_ns == row.mtime_ns
            if ok:
                a_dirs.add(path.parent)
        except (ValueError, OSError):
            pass
        signatures.append([row.id, row.rel_path, row.current_tags, row.current_pictures, row.size, row.mtime_ns])
        left.append(dict(id=row.id, title=T.get_first(row.current_tags, "TITLE") or Path(row.rel_path).stem,
                         disc=T.leading_int(T.get_first(row.current_tags, "DISCNUMBER")) or row.suggested_disc or 1,
                         number=T.leading_int(T.get_first(row.current_tags, "TRACKNUMBER")),
                         format=summary.track_format(row) or f"FLAC {row.sample_rate / 1000:g} kHz/{row.bit_depth} bit", available=ok, duration=row.duration,
                         cover=bool(row.current_pictures), tags=row.current_tags))
    for old in indexed:
        p = access.file(root, old.path, old.signature)
        if p:
            b_dirs.add(p.parent)
        signatures.append([old.id, old.signature])
        right.append(dict(id=old.id, title=old.title, disc=old.disc or 1, number=old.track, format=old.format,
                          duration=old.duration, available=p is not None, cover=old.embedded_cover,
                          tags={**old.album_tags, **(old.browse_tags or {}), "TITLE": [old.title], "ARTIST": [old.artist]}))
    available = bool(left and right) and all(t["available"] for t in left + right)
    a = [
        recordings.recording(
            {**item, "tags": external_ids.from_track(row)},
            audio_key(row.audio_md5, row.sample_rate, row.bit_depth, row.channels) if not row.lossy else None,
        )
        for row, item in zip(incoming, left, strict=True) if item["available"]
    ]
    b = [
        recordings.recording(item, row.audio_key)
        for row, item in zip(indexed, right, strict=True) if item["available"]
    ]
    matches = recordings.align(a, b)
    by_id = {x["id"]: x for x in right}
    suggestions = {}
    for item in left:
        target, reason = matches.get(item["id"], (None, "unmatched"))
        if target and reason != "audio":
            original = by_id[target]
            simple = (item["disc"], item["number"], normalized(item["title"])) == (
                original["disc"], original["number"], normalized(original["title"]))
            if reason == "metadata" and simple:
                item.update(target=target, reason=reason)
                continue
            suggestions[item["id"]] = target
            target = None
        item.update(target=target, reason=reason)
    for item in left:
        if item["id"] in suggestions:
            item["suggestion"] = suggestions[item["id"]]
    result = dict(left=left, right=right, incoming=_extras(a_dirs), existing=_extras(b_dirs),
                  available=available, identity=identity, library_id=other_id, album_id=album.id)
    token = hashlib.sha256(json.dumps([result, signatures], sort_keys=True).encode()).hexdigest()
    if details:
        # Keep the decision token cheap to revalidate on workspace refresh.
        import mutagen

        from . import lossy
        for track, item in zip(indexed, right, strict=True):
            path = access.file(root, track.path, track.signature)
            if path:
                try:
                    if path.suffix.lower() == ".flac":
                        item["tags"] = T.read_flac(path).tags
                    elif path.suffix.lower() in {".mp3", ".m4a", ".opus", ".ogg"}:
                        item["tags"] = lossy.read_lossy(path)[1]
                except (OSError, ValueError, mutagen.MutagenError, lossy.LossyError):
                    item["incomplete"] = True
        for track, item in zip(incoming, left, strict=True):
            item["channels"] = track.channels
        for track, item in zip(indexed, right, strict=True):
            item["channels"] = track.channels
        track_comparison.annotate(left, right, a, b, matches)
        result["publication"] = {
            "incoming": publication_view.summary([external_ids.from_track(t) for t in incoming]),
            "indexed": publication_view.summary([t["tags"] for t in right]),
        }
        result["cover"] = bool(other.cover_path or other.cover_audio)
    choice = album.purchase_choice or {}
    return {**result, "token": token, "choice": choice if available and choice.get("token") == token else None}


def valid_choice(session: Session, settings: Settings, album: Album) -> dict | None:
    from fastapi import HTTPException

    if not album.purchase_choice:
        return None
    try:
        return compare(session, settings, album, album.purchase_choice["library_id"])["choice"]
    except (HTTPException, KeyError):
        return None

def compare_editions(session: Session, settings: Settings, first: int, second: int) -> dict:
    access = Access(settings)

    def side(aid):
        album = session.get(LibraryAlbum, aid)
        folder = session.get(LibraryFolder, album.folder_id) if album else None
        if not folder:
            raise fail(409, "purchase.stale")
        root = access.indexed_root(folder)
        rows = session.exec(select(LibraryTrack).where(LibraryTrack.album_id == aid).order_by(
            col(LibraryTrack.disc), col(LibraryTrack.track), col(LibraryTrack.path))).all()
        if not rows or any(not access.file(root, t.path, t.signature) for t in rows):
            raise fail(409, "purchase.stale")
        items = [dict(id=t.id, disc=t.disc or 1, number=t.track, duration=t.duration, title=t.title, format=t.format, available=True, cover=t.embedded_cover,
                      channels=t.channels, tags={"ARTIST": [t.artist], **t.album_tags, **(t.browse_tags or {})}) for t in rows]
        return items, [recordings.recording(item, row.audio_key) for item, row in zip(items, rows, strict=True)]

    left, a = side(first)
    right, b = side(second)
    matches = recordings.align(a, b)
    for item in left:
        item["target"], item["reason"] = matches.get(item["id"], (None, "unmatched"))
    track_comparison.annotate(left, right, a, b, matches)
    return {"left": left, "right": right}
