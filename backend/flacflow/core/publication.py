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
