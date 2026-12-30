"""The tag schema of the library (DESIGN 18.16): which tags a track is expected to carry.

Settings › Albums and tags › Tags defines three levels:

* ``required`` produces a warning when a track lacks the tag.
* ``recommended`` produces a note when the tag is missing.
* ``keep`` preserves a tag when present, for example an ISRC supplied by a store.

With ``from_schema`` enabled, ``tag_whitelist`` preserves tags from all three lists and the tags
managed by FlacFlow's tools, including international titles, lyrics, sort keys and COMPILATION.

Each tag also has a scope: the ``album`` list (ordered) holds the album-wide tags, the album fields of the Edit panel
and the tags ``check_consistency`` compares across tracks.

The ``tag_whitelist``, ``check_required`` and ``check_consistency`` rules take their tag lists from here when their ``from_schema``
parameter is on (the default of new installs and what the migration sets on the Common pipeline).
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

from ..i18n import LocalizedValueError, Msg
from . import tags as T
from .export import profiles as prof
from .external_ids import REGISTRY
from .publication import ALIASES, KEEP

RECORDING_TAGS = ("ISRC", "MUSICBRAINZ_TRACKID", "MUSICBRAINZ_RELEASETRACKID")
ARTISTIC = ("COMPOSER", "ALBUMCOMPOSER", "LYRICIST", "ARRANGER", "PERFORMER", "ASSOCIATEDPERFORMER", "CHOIR", "CONDUCTOR")
TECHNICAL = ("PRODUCER", "ADDITIONALPRODUCTION", "VOCALPRODUCER", "RECORDINGENGINEER", "MIXER", "MASTERINGENGINEER")
KEEP_GROUPS = {
    "publication": tuple(tag for tag in KEEP if tag not in RECORDING_TAGS),
    "recording": RECORDING_TAGS,
    "stores": tuple(REGISTRY),
    "artistic": ARTISTIC,
    "technical": TECHNICAL,
    "rights": ("COPYRIGHT",),
    "description": ("DESCRIPTION",),
}

# Only these fields can opt out of cleanup for a single guided review.
REVIEW_GROUPS = {
    "publication": (*KEEP_GROUPS["publication"], "LABEL", "ORIGINALDATE", "EDITION"),
    "recording": RECORDING_TAGS,
    "stores": tuple(REGISTRY),
    "names": (*T.ORIGINAL_KEYS, *T.INTL_KEYS, *T.INTL_LIST_KEYS),
}
REVIEW_KEYS = frozenset(tag for fields in REVIEW_GROUPS.values() for tag in fields)

SETTING_TAG_SCHEMA = "tag_schema"
SETTING_ALBUM_FIELDS = "album_fields"  # legacy: read only when the schema has no ``album`` list

DEFAULT_REQUIRED = [
    "ALBUM",
    "ALBUMARTIST",
    "ARTIST",
    "DATE",
    "DISCNUMBER",
    "DISCTOTAL",
    "TITLE",
    "TRACKNUMBER",
    "TRACKTOTAL",
]
DEFAULT_RECOMMENDED = ["GENRE", "ORIGINALDATE", "LABEL"]

SORT_COMPILATION_TAGS = ["ALBUMARTISTSORT", "ARTISTSORT", "COMPILATION"]
LYRICS_TAGS = ["LYRICS", "SYNCEDLYRICS"]  # fetched from LRCLIB (DESIGN 18.1)
INTL_TAGS = [*T.INTL_KEYS, *T.INTL_LIST_KEYS]
MANAGED_TAGS = [*SORT_COMPILATION_TAGS, *LYRICS_TAGS, *INTL_TAGS, "EDITION", "ARTISTS", "ALBUMARTISTS"]

DEFAULT_ALBUM = ["ALBUM", "ALBUMARTIST", "DATE", "GENRE", "ORIGINALDATE", "DISCTOTAL", "LABEL", "COMPILATION"]

Schema = dict[str, list[str]]


# Descriptive categories are independent of retention and album consistency settings.
_IDENTIFIERS = (
    "BARCODE", *ALIASES["BARCODE"], "CATALOGNUMBER", *ALIASES["CATALOGNUMBER"], "ASIN",
    "DISCOGS_RELEASE_ID", *ALIASES["DISCOGS_RELEASE_ID"], *RECORDING_TAGS, *REGISTRY,
    "MUSICBRAINZ_ALBUMID", "MUSICBRAINZ_RELEASEGROUPID", "MUSICBRAINZ_ALBUMARTISTID", "MUSICBRAINZ_ARTISTID",
)
_TRACK_FIELDS = (
    "TITLE", "ARTIST", "ARTISTS", "DISCNUMBER", "TRACKNUMBER", "TRACKTOTAL", "DISCSUBTITLE",
    "REMIXER", *LYRICS_TAGS, "WORK", "GROUPING", "ARTISTSORT", "TITLESORT", "COMMENT", "COPYRIGHT",
    "ENCODER", "ENCODEDBY", "BPM", "REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK", "R128_TRACK_GAIN",
    *(key for key in (*INTL_TAGS, *T.ORIGINAL_KEYS, *T.INTL_CREDIT_KEYS) if "ALBUM" not in key),
)
_ALBUM_FIELDS = (
    *DEFAULT_ALBUM, "ALBUMARTISTS", "EDITION", "SOURCE", "PROVIDER", "PUBLISHER", "ALBUMARTISTSORT",
    "ALBUMSORT", "DESCRIPTION", "REPLAYGAIN_ALBUM_GAIN", "REPLAYGAIN_ALBUM_PEAK", "R128_ALBUM_GAIN",
    *(key for key in (*INTL_TAGS, *T.ORIGINAL_KEYS, *T.INTL_CREDIT_KEYS) if "ALBUM" in key),
    *(key for key in KEEP if key not in _IDENTIFIERS and key not in _TRACK_FIELDS),
)


def metadata_policy(schema: Schema) -> dict:
    """Describe the same roles and requirements used by the workspace without running its rules."""
    return {
        "required": schema["required"], "recommended": schema["recommended"],
        "groups": {
            "albumTags": _ALBUM_FIELDS, "trackTags": _TRACK_FIELDS,
            "artistic": ARTISTIC, "technical": TECHNICAL, "identifiers": _IDENTIFIERS,
        },
        "credits": (*ARTISTIC, *TECHNICAL, *KEEP_GROUPS["rights"]),
    }


def default_schema() -> Schema:
    return {
        "required": list(DEFAULT_REQUIRED),
        "recommended": list(DEFAULT_RECOMMENDED),
        "album": list(DEFAULT_ALBUM),
        "keep": [*KEEP, *REGISTRY],
    }


def _clean(tags: Any) -> list[str]:
    out: list[str] = []
    for t in tags:
        t = str(t).strip().upper()
        if t and t not in out:
            out.append(t)
    return out


def normalize(
    required: list[str], recommended: list[str], album: list[str] | None = None, keep: list[str] | None = None
) -> Schema:
    """Upper-case, de-duplicated; a tag in both lists is required. ``album`` is the ordered list of album-wide
    tags (``None``: the default tags the schema keeps); an album tag that is neither required, recommended nor managed joins
    ``recommended``, so the whitelist can never strip what the Edit panel shows. ``keep`` lists tags the whitelist
    preserves when present, with no note when they are missing (a tag that is also required or recommended is not
    listed there: the higher level wins)."""
    req = _clean(required)
    rec = [t for t in _clean(recommended) if t not in req]
    if album is None:  # older caller: the default album tags the schema still has (or manages)
        alb = [t for t in DEFAULT_ALBUM if t in req or t in rec or t in MANAGED_TAGS]
    else:
        alb = _clean(album)
    for t in alb:
        if t not in req and t not in rec and t not in MANAGED_TAGS:
            rec.append(t)
    kept = [t for t in _clean(keep or []) if t not in req and t not in rec]
    return {"required": req, "recommended": rec, "album": alb, "keep": kept}


def with_album(schema: Schema, album: list[str]) -> Schema:
    return normalize(schema["required"], schema["recommended"], album, schema.get("keep", []))


def keep_keep(schema: Schema, current: list[str]) -> Schema:
    """A schema that came without a ``keep`` list (an older client): the current one is kept."""
    return normalize(schema["required"], schema["recommended"], schema["album"], current)


def keep_album(schema: Schema, current: list[str]) -> Schema:
    """A schema that came without an album list (an older client or document): the current album tags it still
    keeps, so editing required/recommended never reshuffles the album fields."""
    kept = [t for t in current if t in schema["required"] or t in schema["recommended"] or t in MANAGED_TAGS]
    return {**schema, "album": kept}


def validate_schema(v: Any) -> Schema:
    """A submitted schema: ``{"required": [...], "recommended": [...], "album": [...], "keep": [...]}`` of valid tag
    names (``album`` is optional: the default tags the schema keeps; ``keep`` is optional: none)."""
    from .overlay import OverlayError, validate_key

    if not isinstance(v, dict) or not all(isinstance(v.get(k, []), list) for k in ("required", "recommended", "album", "keep")):
        raise LocalizedValueError(Msg("general.tag_schema_shape"))
    lists: dict[str, list[str] | None] = {}
    for level in ("required", "recommended", "album", "keep"):
        if level == "album" and "album" not in v:
            lists[level] = None
            continue
        names = v.get(level, [])
        if not all(isinstance(t, str) for t in names):
            raise LocalizedValueError(Msg("general.tag_schema_shape"))
        for raw in names:
            key = raw.strip()
            if not key:
                continue
            try:
                validate_key(key)
            except OverlayError as exc:
                raise LocalizedValueError(Msg("general.tag_schema_invalid", name=key)) from exc
        lists[level] = names
    return normalize(lists["required"] or [], lists["recommended"] or [], lists["album"], lists["keep"] or [])


def get_schema(session: Session) -> Schema:
    val = prof.get_setting(session, SETTING_TAG_SCHEMA)
    if isinstance(val, dict):
        try:
            schema = validate_schema(val)
        except LocalizedValueError:
            return default_schema()
        if "album" not in val:  # a schema stored before the album scope: the legacy ``album_fields`` setting
            legacy = prof.get_setting(session, SETTING_ALBUM_FIELDS)
            if isinstance(legacy, list) and all(isinstance(k, str) for k in legacy):
                return with_album(schema, legacy)
        return schema
    schema = default_schema()
    legacy = prof.get_setting(session, SETTING_ALBUM_FIELDS)
    if isinstance(legacy, list) and all(isinstance(k, str) for k in legacy):
        return with_album(schema, legacy)
    return schema


def get_album_fields(session: Session) -> list[str]:
    return list(get_schema(session)["album"])


def set_album(session: Session, album: list[str]) -> None:
    """Backward-compatible write of the album fields: updates the schema's ``album`` list."""
    prof.set_setting(session, SETTING_TAG_SCHEMA, with_album(get_schema(session), album))


def whitelist_tags(schema: Schema) -> list[str]:
    """What the whitelist keeps: the schema (required, recommended, keep), plus the tags FlacFlow's tools manage."""
    out = [*schema["required"], *schema["recommended"], *schema.get("keep", [])]
    return [*out, *(t for t in MANAGED_TAGS if t not in out)]


def resolve_params(rule_type: str, params: dict[str, Any], schema: Schema) -> dict[str, Any]:
    """The parameters a rule runs with: ``tag_whitelist`` / ``check_required`` with ``from_schema`` take their
    tag lists from the schema; everything else is returned as it is."""
    if not params.get("from_schema"):
        return params
    if rule_type == "tag_whitelist":
        return {**params, "tags": whitelist_tags(schema)}
    if rule_type == "check_required":
        return {**params, "tags": list(schema["required"]), "recommended": list(schema["recommended"])}
    if rule_type == "check_consistency":
        return {**params, "tags": list(schema["album"])}
    return params
