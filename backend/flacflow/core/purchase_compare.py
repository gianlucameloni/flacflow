"""On-demand comparison of one purchase with a permitted indexed album."""
import hashlib
import json
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ..db.models import Album, AlbumRelease, LibraryAlbum, LibraryFolder, LibraryTrack, Track
from ..i18n import fail
from ..settings import Settings
from . import publication_view, sources, summary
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
    used = set()
    for row, item in zip(incoming, left, strict=True):
        key = audio_key(row.audio_md5, row.sample_rate, row.bit_depth, row.channels) if not row.lossy else None
        candidates = []
        for old, local in zip(indexed, right, strict=True):
            if old.id in used or not local["available"] or not item["available"]:
                continue
            position = (item["disc"], item["number"]) == (local["disc"], local["number"]) and item["number"]
            title = normalized(item["title"]) == normalized(local["title"])
            same = bool(key and key == old.audio_key)
            if same or (position and title):
                candidates.append((4 * int(same) + int(bool(position)) + int(title), old.id, same))
        candidates.sort(reverse=True)
        if candidates and (len(candidates) == 1 or candidates[0][0] > candidates[1][0]):
            _, target, audio = candidates[0]
            item.update(target=target, reason="audio" if audio else "metadata")
            used.add(target)
        else:
            item.update(target=None, reason="uncertain" if candidates else "unmatched")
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
        result["publication"] = {
            "incoming": publication_view.summary([t["tags"] for t in left]),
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
    except HTTPException:
        return None
