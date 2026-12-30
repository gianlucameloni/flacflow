"""Explicit relationships between indexed copies. Suggestions never change playback."""

from collections import Counter, defaultdict
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import or_
from sqlmodel import Session, col, select

from ..db.models import (
    EditionCopy,
    EditionFavorite,
    EditionRejection,
    LibraryAlbum,
    LibraryEvidence,
    LibraryFolder,
    LibraryTrack,
)
from ..i18n import fail
from . import mastering
from .editions import split_title
from .library import Access


def _digest(values: list[str | None]) -> str:
    if not values or not all(values):
        return ""
    return sha256("".join(sorted(values)).encode()).hexdigest()


def reconcile(session: Session) -> None:
    """Preserve existing exact links. Restore only unique, complete sets of file hashes."""
    session.flush()
    copies = session.exec(select(EditionCopy)).all()
    if not copies:
        return
    hashes = defaultdict(list)
    for aid, digest in session.exec(select(LibraryTrack.album_id, LibraryTrack.content_sha256)):
        hashes[aid].append(digest)
    indexed = defaultdict(list)
    for aid, values in hashes.items():
        indexed[_digest(values)].append(aid)
    known = Counter(c.digest for c in copies)
    for copy in copies:
        if copy.album_id not in indexed[copy.digest]:
            copy.album_id = None
    session.flush()
    for copy in copies:
        ids = indexed[copy.digest]
        if copy.digest and known[copy.digest] == len(ids) == 1:
            copy.album_id = ids[0]


def _copy(session: Session, aid: int) -> EditionCopy:
    row = session.exec(select(EditionCopy).where(EditionCopy.album_id == aid)).first()
    if row:
        return row
    album = session.get(LibraryAlbum, aid)
    digest = _digest(session.exec(select(LibraryTrack.content_sha256).where(LibraryTrack.album_id == aid)).all())
    if not album or not digest:
        raise fail(409, "purchase.stale")
    row = EditionCopy(id=str(uuid4()), family=str(uuid4()), edition=str(uuid4()), album_id=aid,
                      digest=digest, label=album.title)
    session.add(row)
    session.flush()
    return row


def _members(session: Session, family: str) -> list[EditionCopy]:
    return list(session.exec(select(EditionCopy).where(EditionCopy.family == family)))


def _pair(left: str, right: str) -> tuple[str, str]:
    return min(left, right), max(left, right)


def choose(session: Session, aid: int, other: int, action: str, profile: int) -> None:
    anchor = _copy(session, aid)
    target = _copy(session, other)
    pair = _pair(anchor.id, target.id)
    rejected = session.get(EditionRejection, pair)
    together = anchor.family == target.family
    if action in ("prefer", "clear"):
        if not together:
            raise fail(409, "purchase.stale")
        old = session.get(EditionFavorite, (profile, anchor.family))
        if action == "prefer":
            session.merge(EditionFavorite(profile_id=profile, family=anchor.family, copy_id=target.id))
        elif old:
            session.delete(old)
    elif aid == other:
        raise fail(409, "purchase.stale")
    elif action == "restore":
        if rejected:
            session.delete(rejected)
    elif action in ("separate", "reject"):
        if together != (action == "separate"):
            raise fail(409, "purchase.stale")
        if together:
            for pref in session.exec(select(EditionFavorite).where(EditionFavorite.copy_id == target.id)):
                session.delete(pref)
            target.family, target.edition = str(uuid4()), str(uuid4())
        if not rejected:
            session.add(EditionRejection(left_id=pair[0], right_id=pair[1]))
    else:
        if not together:
            if len(_members(session, target.family)) > 1:
                if len(_members(session, anchor.family)) > 1:
                    raise fail(409, "purchase.stale")
                anchor, target = target, anchor
            if rejected:
                session.delete(rejected)
            for pref in session.exec(select(EditionFavorite).where(EditionFavorite.family == target.family)):
                if not session.get(EditionFavorite, (pref.profile_id, anchor.family)):
                    session.add(EditionFavorite(profile_id=pref.profile_id, family=anchor.family, copy_id=pref.copy_id))
                session.delete(pref)
            target.family = anchor.family
        if action == "quality":
            target.edition = anchor.edition
        elif target.edition == anchor.edition:
            target.edition = str(uuid4())
    session.commit()


def describe(session: Session, access: Access, album: LibraryAlbum, profile: int) -> dict:
    anchor = session.exec(select(EditionCopy).where(EditionCopy.album_id == album.id)).first()
    members = _members(session, anchor.family) if anchor else []
    by_id = {c.album_id: c for c in members if c.album_id}
    pref = session.get(EditionFavorite, (profile, anchor.family)) if anchor else None
    filters = [col(LibraryAlbum.id).in_([album.id, *by_id])]
    hints = session.exec(select(LibraryEvidence.value).where(LibraryEvidence.album_id == album.id)).all()
    if hints:
        filters.append(col(LibraryAlbum.id).in_(select(LibraryEvidence.album_id).where(col(LibraryEvidence.value).in_(hints))))
    if album.family_key:
        filters.append(LibraryAlbum.family_key == album.family_key)
    if album.release_group_id:
        filters.append(LibraryAlbum.release_group_id == album.release_group_id)
    if album.barcode_key:
        filters.append(LibraryAlbum.barcode_key == album.barcode_key)
    if album.discogs_id:
        filters.append(LibraryAlbum.discogs_id == album.discogs_id)
    rows = session.exec(select(LibraryAlbum, LibraryFolder).join(LibraryFolder).where(or_(*filters))).all()
    ids = [a.id for a, _ in rows]
    tracks = defaultdict(list)
    for t in session.exec(select(LibraryTrack).where(col(LibraryTrack.album_id).in_(ids))):
        tracks[t.album_id].append(t)
    items = []
    for a, folder in rows:
        member = by_id.get(a.id)
        state = "member" if member or a.id == album.id else "suggestion"
        if not member and anchor:
            other = session.exec(select(EditionCopy).where(EditionCopy.album_id == a.id)).first()
            if other and session.get(EditionRejection, _pair(anchor.id, other.id)):
                state = "rejected"
        root = access.indexed_root(folder)
        quality = sorted({f"{t.bit_depth}/{t.sample_rate / 1000:g}" for t in tracks[a.id] if t.bit_depth and t.sample_rate})
        items.append({"id": a.id, "title": a.title, "label": a.edition_tag or split_title(a.title)[1] or a.edition,
                      "mastering": mastering.common([t.album_tags for t in tracks[a.id]]),
                      "formats": a.formats, "quality": quality, "folder": a.folder, "tracks": a.track_count,
                      "edition": member.edition if member else None, "state": state,
                      "preferred": bool(pref and member and pref.copy_id == member.id),
                      "available": bool(tracks[a.id]) and all(access.file(root, t.path, t.signature) for t in tracks[a.id])})
    for member in members:
        if not member.album_id:
            items.append({"id": None, "title": member.label, "edition": member.edition, "state": "member",
                          "available": False, "preferred": bool(pref and pref.copy_id == member.id)})
    return {"items": items, "family": anchor.family if anchor else None}


def representatives(session: Session, conditions: list, profile: int) -> tuple[dict, list[int]]:
    """Restrict candidates to matching albums before choosing a family representative."""
    matched = set(session.exec(
        select(LibraryTrack.album_id).join(LibraryAlbum).where(
            *conditions, col(LibraryAlbum.id).in_(select(EditionCopy.album_id)),
        ).distinct()
    ))
    families = defaultdict(list)
    for row in session.exec(select(EditionCopy)):
        families[row.family].append(row)
    favorites = {f.family: f.copy_id for f in session.exec(
        select(EditionFavorite).where(EditionFavorite.profile_id == profile)
    )}
    cards, hidden = {}, []
    for family, members in families.items():
        candidates = [m for m in members if m.album_id in matched]
        if len(members) < 2 or not candidates:
            continue
        favorite = next((m for m in members if m.id == favorites.get(family)), None)
        first = favorite if favorite in candidates else min(candidates, key=lambda m: m.album_id)
        hidden.extend(m.album_id for m in candidates if m != first)
        cards[first.album_id] = {"edition_count": len({m.edition for m in members}), "copy_count": len(members),
                                 "favorite_missing": bool(favorite and favorite.album_id is None)}
    return cards, hidden
