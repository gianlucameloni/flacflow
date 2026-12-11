"""The tag schema of the library (DESIGN 18.16): which tags a track is expected to carry.

Two levels, one place to edit them (Settings › Albums and tags › Tags):

* ``required``    the pipeline warns (a decision) when a track lacks one: ``check_required``;
* ``recommended`` kept by the whitelist and reported as a note when missing: the tags FlacFlow can fill from
  online databases, so the library stays uniform (every album has a GENRE, not just some).

Every other tag is removed by the ``tag_whitelist`` rule. The tags FlacFlow's own tools write (international
titles, lyrics, sort keys, COMPILATION) are *managed*: the whitelist never removes them, whatever the schema says.

The ``tag_whitelist`` and ``check_required`` rules take their tag lists from here when their ``from_schema``
parameter is on (the default of new installs and what the migration sets on the Common pipeline).
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

from ..i18n import LocalizedValueError, Msg
from .export import profiles as prof

SETTING_TAG_SCHEMA = "tag_schema"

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
INTL_TAGS = ["ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL"]  # DESIGN 18.10
MANAGED_TAGS = [*SORT_COMPILATION_TAGS, *LYRICS_TAGS, *INTL_TAGS]

Schema = dict[str, list[str]]


def default_schema() -> Schema:
    return {"required": list(DEFAULT_REQUIRED), "recommended": list(DEFAULT_RECOMMENDED)}


def normalize(required: list[str], recommended: list[str]) -> Schema:
    """Upper-case, de-duplicated; a tag in both lists is required."""
    req: list[str] = []
    for t in required:
        t = str(t).strip().upper()
        if t and t not in req:
            req.append(t)
    rec: list[str] = []
    for t in recommended:
        t = str(t).strip().upper()
        if t and t not in req and t not in rec:
            rec.append(t)
    return {"required": req, "recommended": rec}


def validate_schema(v: Any) -> Schema:
    """A submitted schema: ``{"required": [...], "recommended": [...]}`` of valid tag names."""
    from .overlay import OverlayError, validate_key

    if not isinstance(v, dict) or not all(isinstance(v.get(k, []), list) for k in ("required", "recommended")):
        raise LocalizedValueError(Msg("general.tag_schema_shape"))
    lists: dict[str, list[str]] = {}
    for level in ("required", "recommended"):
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
    return normalize(lists["required"], lists["recommended"])


def get_schema(session: Session) -> Schema:
    val = prof.get_setting(session, SETTING_TAG_SCHEMA)
    if isinstance(val, dict):
        try:
            return validate_schema(val)
        except LocalizedValueError:
            pass
    return default_schema()


def whitelist_tags(schema: Schema) -> list[str]:
    """What the whitelist keeps: the schema, plus the tags FlacFlow's tools manage."""
    out = [*schema["required"], *schema["recommended"]]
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
    return params
