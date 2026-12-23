"""Metadata normalization shared by the library index and legacy backfill."""

from __future__ import annotations

import re
from typing import Any

from . import tags as T
from .library_credits import credit_fields
from .library_stats import metrics
from .rules.split_feat import DEFAULT_MARKERS, _compile, split_value
from .versions import normalized

TAG_KEYS = (
    "TITLE", "ARTIST", "ARTISTS", "ALBUM", "ALBUMARTIST", "ALBUMARTISTS", "DATE", "ORIGINALDATE", "GENRE", "LABEL", "SOURCE",
    "PROVIDER", "COMPOSER", "WORK", "PERFORMER", "CONDUCTOR", "PRODUCER", "REMIXER", "GROUPING", "GUESTARTIST", "GUESTARTISTS",
    "FEATUREDARTIST", "FEATUREDARTISTS", "MUSICBRAINZ_TRACKID", "MUSICBRAINZ_ARTISTID", *T.ORIGINAL_KEYS, *T.INTL_KEYS, *T.INTL_LIST_KEYS,
)
_FEATURE = _compile(DEFAULT_MARKERS)
_YEAR = re.compile(r"^[0-9]{4}(?![0-9])")


def read_tags(tags: T.Tags) -> T.Tags:
    # Each entry is one actual tag value. Names such as "Earth, Wind & Fire" stay intact.
    return {key: values for key in TAG_KEYS
            if (values := [v.strip()[:500] for v in T.get_values(tags, key)[:64] if v.strip()])}


def _credits(values: list[str], others: list[str]) -> tuple[list[str], list[str]]:
    main = []
    guests = []
    for value in values:
        split = split_value(value, _FEATURE)
        if split is None:
            main.append(value)
        else:
            if split.main:
                main.append(split.main)
            guests.append(split.guests)
    if not main:
        return others, guests
    known = {normalized(v) for v in main}
    # The singular fields carry the display/main credit. FlacFlow's split_feat rule
    # stores the main artists and guests separately in the plural list.
    known_guests = {normalized(v) for v in guests}
    if main and not any(normalized(v) in known for v in others):
        # A combined display credit can represent several credited primary artists.
        joined = " ".join(re.sub(r"[&,;/+]", " ", v) for v in others)
        if normalized(joined) in {normalized(re.sub(r"[&,;/+]", " ", v)) for v in main}:
            main = others
            known = {normalized(v) for v in main}
    for v in others:
        if normalized(v) in known_guests:
            continue
        if normalized(v) not in known:
            guests.append(v)
    return main, guests


def browse_values(
    track: dict[str, Any], album: dict[str, Any], kind: str,
) -> tuple[str, list[dict[str, str]]]:
    tags = track["browse_tags"]
    if tags is None:
        # Legacy entries have fallback titles, artist display credits and album tags.
        # Refresh will read the full metadata for these files.
        tags = {**track["album_tags"], "TITLE": [track["title"]], "ARTIST": [track["artist"]]}
    artist_tags = tags.get("ARTIST", [])
    album_artist_tags = tags.get("ALBUMARTIST", [])
    main, guests = _credits(artist_tags, tags.get("ARTISTS", []))
    album_main, album_guests = _credits(album_artist_tags, tags.get("ALBUMARTISTS", []))
    guests += album_guests
    for field in ("TITLE", "TITLE_ORIGINAL", "TITLE_INTL", "ARTIST_ORIGINAL", "ARTIST_INTL",
                  "ALBUMARTIST_ORIGINAL", "ALBUMARTIST_INTL"):
        for value in tags.get(field, []):
            if split := split_value(value, _FEATURE):
                guests.append(split.guests)
    for field in ("GUESTARTIST", "GUESTARTISTS", "FEATUREDARTIST", "FEATUREDARTISTS"):
        guests.extend(tags.get(field, []))

    versions = [v for field in (*T.ORIGINAL_KEYS, *T.INTL_KEYS, *T.INTL_LIST_KEYS) for v in tags.get(field, [])]
    codec, _, resolution = track["format"].partition(" ")
    rate = track["sample_rate"]
    fields = {
        "artist": [*main, *album_main, *guests,
                   *(v for field in ("ARTIST_ORIGINAL", "ARTIST_INTL", "ALBUMARTIST_ORIGINAL", "ALBUMARTIST_INTL",
                                     *T.INTL_LIST_KEYS)
                     for v in tags.get(field, []))],
        "main_artist": main + album_main, "guest_artist": guests,
        "albumartist": tags.get("ALBUMARTISTS") or album_artist_tags,
        "genre": tags.get("GENRE", []), "label": tags.get("LABEL", []),
        "year": [m[0] for v in tags.get("DATE", []) if (m := _YEAR.match(v))],
        "format": [codec], "resolution": [resolution or (f"{rate / 1000:g} kHz" if rate else "")],
        "source": [kind, album["provider"], album["source"], *tags.get("SOURCE", []), *tags.get("PROVIDER", [])],
        "composer": tags.get("COMPOSER", []), "work": tags.get("WORK", []), "performer": tags.get("PERFORMER", []),
        "conductor": tags.get("CONDUCTOR", []), "grouping": tags.get("GROUPING", []),
        "missing": [],
    }
    if track["browse_tags"] is not None:
        fields["missing"] = [
            name for name, values in {
                "title": tags.get("TITLE"), "artist": artist_tags, "album": tags.get("ALBUM"),
                "albumartist": album_artist_tags, "genre": fields["genre"], "label": fields["label"], "year": fields["year"],
            }.items() if not values
        ]
    if not (album["cover_path"] or album["cover_audio"]):
        fields["missing"].append("art")
    fields.update(credit_fields(tags, fields))
    fields.update(metrics(track, tags))
    values = []
    for field, names in fields.items():
        unique: dict[str, str] = {}
        for name in names:
            if key := normalized(name):
                unique.setdefault(key, name)
        values.extend({"field": field, "key": key, "value": name} for key, name in unique.items())
    search_text = normalized(" ".join(v for v in [
        track["title"], track["artist"], track["path"], track["format"], *versions,
        *(name for field, names in fields.items() if not field.startswith("credit_") and field not in {"missing", "bitrate", "quality", "decade", "original_decade"} for name in names),
    ] if v))
    return search_text, values
