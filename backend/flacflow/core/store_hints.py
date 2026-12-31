"""Translate a bounded list of local store fields into suggestions, never edits."""
from . import publication, recordings, tags
from .editions import split_title
from .external_ids import from_track

RELEASE_TAGS = "QOBUZ_ALBUM_RELEASE_TAGS"


def local_tags(track):
    row = from_track(track)
    if tags.find_key(row, RELEASE_TAGS) is None and (values := tags.get_values(track.original_tags, RELEASE_TAGS)):
        row[RELEASE_TAGS] = values
    return row


def recording_hints(tracks, allowed):
    result = {}
    for track in tracks:
        values = local_tags(track)
        if not tags.get_values(values, "QOBUZ_TRACK_ISRC"):
            continue
        data = publication.evidence([values], "ISRC", store=True)
        current = tags.get_values(values, "ISRC")
        if len(tags.get_values(values, "QOBUZ_TRACK_ISRC")) != 1:
            data["conflict"] = True
        if data["value"]:
            _, invalid = recordings.identifiers({"ISRC": [data["value"]]})
            if invalid:
                data["conflict"] = True
        if current and not data["conflict"]:
            continue
        if current or data["conflict"] or "ISRC" not in allowed or tags.get_values(track.original_tags, "ISRC"):
            data["value"] = None
        result[f"ISRC:{track.id}"] = {**data, "tag": "ISRC", "ids": [track.id]}
    return result


_EDITION_LABELS = {
    "deluxe": "Deluxe Edition",
    "expanded": "Expanded Edition",
    "super-deluxe": "Super Deluxe Edition",
    "anniversary": "Anniversary Edition",
    "remastered": "Remastered",
}


def _edition_key(value: str) -> str:
    return " ".join(value.casefold().replace("-", " ").split()).removesuffix(" edition")


def edition_hint(rows: list[tags.Tags], info: dict, title: str | None, custom: tuple[str, ...] = ()) -> dict | None:
    """Compare local release flags with the album title and explicit aliases."""
    flags = [
        {v.strip().casefold() for v in tags.get_values(row, RELEASE_TAGS)} & _EDITION_LABELS.keys()
        for row in rows
    ]
    recognized = sorted(set().union(*flags))
    if not recognized:
        return None
    sources = dict(info["sources"])
    sources[RELEASE_TAGS] = recognized
    titles = sorted({suffix for row in rows for name in tags.get_values(row, "ALBUM")
                     if (suffix := split_title(name.strip(), custom)[1])})
    if titles:
        sources["ALBUM"] = titles
    labels = {_edition_key(v) for values in sources.values() for v in values}
    conflict = info["conflict"] or len(labels) != 1
    if not conflict and not all(flags):
        return None
    value = info["value"] or title or _EDITION_LABELS[recognized[0]]
    return {"sources": sources, "conflict": conflict, "value": None if conflict else value}
