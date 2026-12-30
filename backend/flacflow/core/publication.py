"""Names to retain independently of whether a missing value merits a suggestion."""

ALIASES = {
    "EDITION": ("ALBUMEDITION", "ALBUMVERSION"),
    "CATALOGNUMBER": ("CATALOG", "CATALOGNO", "CATNO"),
    "BARCODE": ("UPC", "EAN"),
    "LABEL": ("RECORDLABEL",),
    "MEDIA": ("MEDIATYPE",),
    "DISCOGS_RELEASE_ID": ("DISCOGS_RELEASEID",),
}

# Keep ambiguous source fields verbatim. They cannot establish a canonical value.
RELEASE_FIELDS = (
    "CATALOGNUMBER", "BARCODE", "MEDIA", "RELEASECOUNTRY", "RELEASETYPE", "RELEASESTATUS",
    "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "DISCOGS_RELEASE_ID",
)
KEEP = (
    *RELEASE_FIELDS, "MUSICBRAINZ_ALBUMARTISTID", "MUSICBRAINZ_TRACKID", "MUSICBRAINZ_RELEASETRACKID",
    "ISRC", "ASIN", "MASTERING", "REMASTERDATE", "COUNTRY", "RELEASECOMMENT",
    *(alias for names in ALIASES.values() for alias in names),
)


def value_key(tag: str, raw: str) -> str:
    """Compare equivalent UPC-A and EAN-13 values without changing stored digits."""
    from .external_ids import REGISTRY, key
    from .tag_formats import canonical

    if tag in REGISTRY:
        return key(tag, raw.strip()) or ""
    value = canonical(tag, raw)
    if not value:
        return ""
    if tag == "DISCTOTAL" and value.isascii() and value.isdigit() and len(value) <= 4:
        return value.lstrip("0")
    if tag == "BARCODE":
        return value.zfill(13) if value.isascii() and value.strip("0") else ""
    if tag == "DISCOGS_RELEASE_ID" and not (value.isascii() and value.isdigit() and value.strip("0")):
        return ""
    return " ".join(value.casefold().split())


STORE_ALIASES = {
    "BARCODE": ("QOBUZ_ALBUM_UPC",),
    "LABEL": ("QOBUZ_ALBUM_LABEL",),
    "ORIGINALDATE": ("QOBUZ_ALBUM_RELEASE_DATE_ORIGINAL",),
    "DISCTOTAL": ("QOBUZ_ALBUM_MEDIA_COUNT",),
    "ISRC": ("QOBUZ_TRACK_ISRC",),
}


def evidence(rows: list[dict], tag: str, *, store: bool = False) -> dict:
    """Require one consistent value per track, preserving source names for review."""
    from .tags import get_values

    names = (tag, *ALIASES.get(tag, ()), *(STORE_ALIASES.get(tag, ()) if store else ()))
    sources = {}
    seen = set()
    complete = True
    for tags in rows:
        present = False
        for name in names:
            for raw in get_values(tags, name):
                if raw.strip():
                    present = True
                    sources.setdefault(name, {}).setdefault(raw.strip(), None)
                    seen.add(value_key(tag, raw))
        complete &= present
    conflict = len(seen) > 1 or "" in seen
    value = None
    if complete and not conflict:
        value = next((raw for name in names for raw in sources.get(name, ())), None)
    return {"value": value, "conflict": conflict, "sources": {k: list(v) for k, v in sources.items()}}
