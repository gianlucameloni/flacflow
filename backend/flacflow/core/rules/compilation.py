"""compilation: album-level ALBUMARTIST / COMPILATION for various-artists albums.

* The tracks have different ARTIST values and no track has an ALBUMARTIST (and none says
  ``COMPILATION=0``): ALBUMARTIST is set to the configured value (default «Various Artists») and
  COMPILATION to 1, on every track.
* Some track has ``COMPILATION=1`` (also ``true`` / ``yes``): ALBUMARTIST is made present where it is
  missing, with the value the other tracks already have (the most frequent) or else the configured
  one, and COMPILATION=1 is added to the tracks that lack it.

Existing values are never overwritten. When comparing artists a guest is ignored (``A feat. B`` counts
as ``A``) and case and spaces do not matter, so «Artist» and «artist» are the same artist.
A single-artist album is left alone.
"""

from __future__ import annotations

import re
from collections import Counter

from pydantic import BaseModel, field_validator

from ...i18n import LocalizedValueError, Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, TrackState, clone_tracks, param

DEFAULT_VALUE = "Various Artists"
_TRUE = {"1", "true", "yes", "y"}
_FALSE = {"0", "false", "no", "n"}
_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)


class Params(BaseModel):
    value: str = param(
        DEFAULT_VALUE,
        "string",
        "Valore di ALBUMARTIST",
        "Usato per gli album di artisti diversi, quando manca l'artista dell'album.",
    )

    @field_validator("value")
    @classmethod
    def _value(cls, v: str) -> str:
        if not v.strip():
            raise LocalizedValueError(Msg("rule.compilation_value"))
        return v.strip()


def _flag(t: TrackState) -> bool | None:
    raw = (T.get_first(t.tags, "COMPILATION") or "").strip().casefold()
    return True if raw in _TRUE else False if raw in _FALSE else None


def _artist_key(t: TrackState) -> str:
    vals = [v for v in T.get_values(t.tags, "ARTIST") if v.strip()]
    first = vals[0] if vals else ""
    return re.sub(r"\s+", " ", _FEAT.sub("", first)).strip().casefold()


def _albumartist(t: TrackState) -> str:
    return next((v.strip() for v in T.get_values(t.tags, "ALBUMARTIST") if v.strip()), "")


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    flags = [_flag(t) for t in tracks]
    existing = [_albumartist(t) for t in tracks]
    if any(f is True for f in flags):
        common = Counter(a for a in existing if a).most_common(1)
        value = common[0][0] if common else params.value
        for t, a, f in zip(tracks, existing, flags, strict=True):
            if not a:
                t.tags = T.set_values(t.tags, "ALBUMARTIST", [value])
            if f is None and not any(v.strip() for v in T.get_values(t.tags, "COMPILATION")):
                t.tags = T.set_values(t.tags, "COMPILATION", ["1"])
    elif (
        not any(existing)
        and not any(f is False for f in flags)
        and len({k for t in tracks if (k := _artist_key(t))}) > 1
    ):
        for t in tracks:
            t.tags = T.set_values(t.tags, "ALBUMARTIST", [params.value])
            t.tags = T.set_values(t.tags, "COMPILATION", ["1"])
    return RuleResult(tracks)


RULE = RuleType(
    "compilation",
    "Compilation",
    "Album di artisti diversi senza artista dell'album: imposta ALBUMARTIST («Various Artists») e COMPILATION=1.",
    Params,
    run,
)
