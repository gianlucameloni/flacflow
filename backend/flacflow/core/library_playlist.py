"""Resolve persisted Library track IDs and export playable entries through the current index permissions."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import Literal

from sqlalchemy import func
from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack
from .library import Access

Availability = Literal["available", "offline", "stale", "missing"]


@dataclass(frozen=True)
class Entry:
    status: Availability
    track: LibraryTrack | None = None
    path: Path | None = None


def indexed_tracks():
    return (
        select(LibraryTrack, LibraryAlbum, LibraryFolder)
        .join(LibraryAlbum, col(LibraryAlbum.id) == col(LibraryTrack.album_id))
        .join(LibraryFolder, col(LibraryFolder.id) == col(LibraryAlbum.folder_id))
    )


def selected(ids: Iterable[int]):
    return select(func.json_each(json.dumps(list(ids))).table_valued("value").c.value)


def resolve(session: Session, access: Access, ids: list[int]) -> dict[int, Entry]:
    found = dict.fromkeys(ids, Entry("missing"))
    roots: dict[int | None, Path | None] = {}
    for batch in batched(found, 400):  # Some SQLite builds cap all statements at 999 parameters.
        rows = session.exec(
            select(LibraryTrack, LibraryFolder)
            .join(LibraryAlbum, col(LibraryAlbum.id) == col(LibraryTrack.album_id))
            .join(LibraryFolder, col(LibraryFolder.id) == col(LibraryAlbum.folder_id))
            .where(col(LibraryTrack.id).in_(batch))
        )
        for track, folder in rows:
            assert track.id is not None
            if folder.id not in roots:
                roots[folder.id] = access.indexed_root(folder)
            root = roots[folder.id]
            if root is None:
                found[track.id] = Entry("offline")
                continue
            path = access.file(root, track.path, track.signature)
            found[track.id] = Entry("available", track, path) if path is not None and os.access(path, os.R_OK) else Entry("stale")
    return found


def m3u8(ids: list[int], entries: dict[int, Entry]) -> tuple[str, int]:
    lines = ["#EXTM3U"]
    skipped = 0
    for track_id in ids:
        entry = entries[track_id]
        if entry.track is None or entry.path is None:
            skipped += 1
            continue
        track = entry.track
        title = " - ".join(filter(None, (track.artist, track.title)))
        lines.append(f"#EXTINF:{int(track.duration)},{' '.join(title.splitlines())}")
        path = str(entry.path)
        # A filename can contain line breaks or undecodable filesystem bytes on POSIX.
        if len(path.splitlines()) != 1 or not path.isprintable():
            path = entry.path.as_uri()
        lines.append(path)
    return "\n".join(lines) + "\n", skipped
