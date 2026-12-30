"""Small, local-only catalog keys. No provider detection or network lookups."""

import re
from collections import defaultdict

from sqlmodel import Session, col, delete, insert, select

from ..db.models import LibraryAlbum, LibraryEvidence
from . import tags
from .editions import family_key

# Source field -> service, scope, format. Numeric and public IDs are distinct.
REGISTRY = {
    "QOBUZ_ALBUM_ID": ("qobuz", "album", r"[A-Za-z0-9]{1,64}"),
    "QOBUZ_ALBUM_NUMERIC_ID": ("qobuz", "album_numeric", r"[1-9][0-9]{0,19}"),
    "QOBUZ_TRACK_ID": ("qobuz", "track", r"[1-9][0-9]{0,19}"),
}
CATALOG_FIELDS = ("QOBUZ_ALBUM_UPC", "QOBUZ_ALBUM_LABEL", "QOBUZ_ALBUM_RELEASE_DATE_ORIGINAL",
                  "QOBUZ_ALBUM_MEDIA_COUNT", "QOBUZ_ALBUM_TRACKS_COUNT", "QOBUZ_TRACK_ISRC",
                  "QOBUZ_TRACK_DURATION", "QOBUZ_ALBUM_DURATION")
ALBUM_IDS = tuple(k for k, (_, scope, _) in REGISTRY.items() if scope != "track")


def key(field, raw):
    service, scope, pattern = REGISTRY[field]
    return f"{service}:{scope}:{raw}" if re.fullmatch(pattern, raw) else None


def single(values, field):
    items = tags.get_values(values, field)
    return items[0].strip() if len(items) == 1 else ""


def keys(rows):
    if not rows:
        return set()
    result = set()
    for field in ALBUM_IDS:
        values = {single(t, field) for t in rows}
        if len(values) == 1 and (value := key(field, values.pop())):
            result.add(value)
    for suffix in ("", "_INTL", "_ORIGINAL"):
        names = {
            family_key(
                single(t, "ALBUMARTIST" + suffix)
                or single(t, "ARTIST" + suffix)
                or single(t, "ALBUMARTIST")
                or single(t, "ARTIST"),
                single(t, "ALBUM" + suffix) or single(t, "ALBUM"),
            )
            for t in rows
        }
        if len(names) == 1 and (name := names.pop()) and len(name) <= 1024:
            result.add("family:" + name)
    return result


def update(session: Session, folder_id: int, targets):
    previous = defaultdict(set)
    for aid, value in session.exec(
        select(LibraryEvidence.album_id, LibraryEvidence.value)
        .join(LibraryAlbum, LibraryAlbum.id == LibraryEvidence.album_id)
        .where(LibraryAlbum.folder_id == folder_id)
    ):
        previous[aid].add(value)
    changed = []
    batch = []
    for aid, rows in targets:
        new = keys(rows)
        if previous[aid] != new:
            changed.append(aid)
            batch.extend(dict(album_id=aid, value=v) for v in new)
    for i in range(0, len(changed), 500):
        session.execute(
            delete(LibraryEvidence).where(col(LibraryEvidence.album_id).in_(changed[i : i + 500]))
        )
    if batch:
        session.execute(insert(LibraryEvidence), batch)


def from_track(track):
    """Consult original catalog fields locally even after a whitelist rule."""
    result = dict(track.current_tags)
    for field in (*REGISTRY, *CATALOG_FIELDS):
        if not tags.get_values(result, field) and (values := tags.get_values(track.original_tags, field)):
            result[field] = values
    return result


def numeric(values, field):
    raw = single(values, field)
    return int(raw) if raw.isascii() and raw.isdigit() and 0 < len(raw) <= 7 and int(raw) else None
