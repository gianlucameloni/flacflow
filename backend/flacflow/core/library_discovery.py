"""Small album selections from the local index, independent of listening history."""

from datetime import UTC, datetime

from sqlalchemy import func
from sqlmodel import Session, col, select

from ..db.models import LibraryAlbum, LibraryFolder, LibraryTrack, LibraryTrackValue
from . import library
from .library_formats import grouped, selected_ids

SIZE = 12


def cards(session: Session, access: library.Access, ids: list[int]) -> list[dict]:
    if not ids:
        return []
    rows = session.exec(select(LibraryAlbum, LibraryFolder).join(LibraryFolder).where(col(LibraryAlbum.id).in_(ids)))
    found = {}
    for album, folder in rows:
        available = access.file(access.indexed_root(folder), album.sample_path, album.sample_signature) is not None
        found[album.id] = library.album_view(album, folder, available)
    return [found[i] for i in ids if i in found]


def home(session: Session, access: library.Access, offset: int, preferred: str = "FLAC") -> dict:
    groups = grouped(session, [], preferred)
    hidden = [v.id for group in groups.values() for v in group[1:]]
    visible = col(LibraryTrack.album_id).not_in(selected_ids(hidden))
    aid = col(LibraryAlbum.id)
    albums = select(aid).where(aid.not_in(selected_ids(hidden)))
    count = session.exec(select(func.count()).select_from(albums.subquery())).one()
    day = datetime.now(UTC).toordinal()
    featured = session.exec(albums.order_by(aid).offset(day % max(count, 1)).limit(1)).all()
    date = col(LibraryAlbum.first_indexed_at)
    arrivals = session.exec(albums.where(date.is_not(None)).order_by(date.desc(), aid.desc())
                            .offset(offset).limit(SIZE + 1)).all()
    sample = session.exec(albums.order_by(func.random()).limit(SIZE)).all()
    fmt = col(LibraryTrack.format)
    hires = session.exec(select(LibraryTrack.album_id).where(
        fmt.startswith("FLAC ") | fmt.startswith("ALAC "),
        (col(LibraryTrack.sample_rate) > 48000) | fmt.endswith("/24 bit") | fmt.endswith("/32 bit"),
    ).distinct().order_by(col(LibraryTrack.album_id).desc()).limit(SIZE)).all()

    value = LibraryTrackValue
    pairs = select(col(value.key), func.min(value.value).label("name"), LibraryTrack.album_id).join(
        LibraryTrack, col(LibraryTrack.id) == col(value.track_id)
    ).where(value.field == "genre", visible).group_by(value.key, LibraryTrack.album_id).subquery()
    ranked = select(pairs.c.name, pairs.c.album_id, func.count().over(partition_by=pairs.c.key).label("total"),
                    func.row_number().over(partition_by=pairs.c.key, order_by=pairs.c.album_id.desc()).label("pos"),
                    pairs.c.key).subquery()
    genres = {}
    for row in session.execute(select(ranked).where(ranked.c.pos <= 4).order_by(
            ranked.c.total.desc(), ranked.c.key, ranked.c.pos).limit(4 * SIZE)):
        genres.setdefault(row.key, {"name": row.name, "ids": []})["ids"].append(row.album_id)
        if len(genres) == SIZE and row.pos == min(row.total, 4):
            break
    decades = {}
    for year in session.exec(select(value.value).where(value.field == "year").distinct().order_by(value.value)):
        if year.isdigit() and 1950 <= int(year) <= datetime.now(UTC).year:
            decades.setdefault(year[:3] + "0", []).append(year)
    ids = list(dict.fromkeys([*featured, *arrivals[:SIZE], *sample, *hires,
                              *(i for group in genres.values() for i in group["ids"])]))
    results = cards(session, access, ids)
    for album in results:
        if album["id"] in groups:
            album["variants"] = [{"id": v.id, "codec": v.codec} for v in groups[album["id"]]]
    return {"albums": results, "featured": next(iter(featured), None),
            "recent": arrivals[:SIZE], "more": len(arrivals) > SIZE, "sample": sample,
            "hires": hires, "genres": list(genres.values()), "decades": decades}
