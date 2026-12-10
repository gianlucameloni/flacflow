"""normalize_date: DATE-like tags as ``YYYY-MM-DD`` (DESIGN 18.8).

Stores write dates as ISO timestamps (``2014-01-01T00:00:00.000Z``) or with other separators; players and the
ID3 ``TDRC`` frame want ``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``. Converted value by value:

* ``YYYY-MM-DDThh:mm[:ss[.fff]][Z|±hh[:mm]]`` -> ``YYYY-MM-DD`` (the time and the zone are dropped);
* ``YYYY/MM/DD`` and ``YYYY.MM.DD`` -> ``YYYY-MM-DD``;
* ``YYYYMMDD`` -> ``YYYY-MM-DD``;
* a timestamp at midnight of January 1st becomes just ``YYYY`` (``placeholder_year_only``): that is how
  stores write a release whose day they do not know. A plain ``YYYY-01-01`` has no time part and is kept.

Only real calendar dates are converted; ``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD`` and anything unrecognised stay as
they are, without a warning.
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel

from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param

_ISO = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d+))?)?(?:Z|[+-]\d{2}(?::?\d{2})?)?",
    re.IGNORECASE,
)
_SEPARATED = re.compile(r"(\d{4})([/.])(\d{2})\2(\d{2})")
_COMPACT = re.compile(r"(\d{4})(\d{2})(\d{2})")


class Params(BaseModel):
    tags: list[str] = param(["DATE", "ORIGINALDATE"], "list[string]", "Tag", "Tag di data da normalizzare.")
    placeholder_year_only: bool = param(
        True,
        "bool",
        "Mezzanotte del 1° gennaio = solo anno",
        "Un orario 00:00 del 1° gennaio (come scrivono i negozi quando il giorno è ignoto) diventa solo «YYYY». "
        "Un «YYYY-01-01» senza orario resta com'è.",
    )


def _valid(y: str, m: str, d: str) -> bool:
    try:
        date(int(y), int(m), int(d))
    except ValueError:
        return False
    return True


def normalize_value(value: str, placeholder_year_only: bool = True) -> str:
    """The normalised form of one date value, or ``value`` itself when it is not a recognised date."""
    v = value.strip()
    if m := _ISO.fullmatch(v):
        y, mo, d, hh, mi, ss, frac = m.groups()
        if not _valid(y, mo, d):
            return value
        midnight = int(hh) == 0 and int(mi) == 0 and int(ss or 0) == 0 and int(frac or 0) == 0
        if placeholder_year_only and midnight and mo == "01" and d == "01":
            return y
        return f"{y}-{mo}-{d}"
    if m := _SEPARATED.fullmatch(v):
        y, _, mo, d = m.groups()
        return f"{y}-{mo}-{d}" if _valid(y, mo, d) else value
    if m := _COMPACT.fullmatch(v):
        y, mo, d = m.groups()
        return f"{y}-{mo}-{d}" if _valid(y, mo, d) else value
    return value


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    for t in tracks:
        for tag in params.tags:
            key = T.find_key(t.tags, tag.strip())
            if key is None:
                continue
            new = [normalize_value(v, params.placeholder_year_only) for v in t.tags[key]]
            if new != t.tags[key]:
                t.tags = T.set_values(t.tags, key, new)
    return RuleResult(tracks)


RULE = RuleType(
    "normalize_date",
    "Normalizza le date",
    "Scrive DATE e ORIGINALDATE come YYYY-MM-DD: toglie orario e fuso dei timestamp ISO "
    "(2014-01-01T00:00:00.000Z) e accetta YYYY/MM/DD, YYYY.MM.DD e YYYYMMDD. Se l'orario è mezzanotte "
    "del 1° gennaio lascia solo l'anno.",
    Params,
    run,
)
