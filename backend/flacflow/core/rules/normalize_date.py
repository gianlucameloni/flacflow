"""normalize_date: DATE-like tags as ``YYYY[-MM-DD]`` (DESIGN 18.8, 18.17). A thin wrapper over core/tag_formats.py.

Stores write dates as ISO timestamps (``2014-01-01T00:00:00.000Z``) or with other separators; players and the
ID3 ``TDRC`` frame want ``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``. Converted value by value:

* ``YYYY-MM-DDThh:mm[:ss[.fff]][Z|±hh[:mm]]`` -> ``YYYY-MM-DD`` (the time and the zone are dropped);
* ``YYYY/MM/DD`` and ``YYYY.MM.DD`` -> ``YYYY-MM-DD``;
* ``YYYYMMDD`` -> ``YYYY-MM-DD``;
* a timestamp at midnight of January 1st becomes just ``YYYY`` (``placeholder_year_only``): that is how
  stores write a release whose day they do not know. A plain ``YYYY-01-01`` has no time part and is kept.

The global ``date_precision`` (Settings > Formats) applies to DATE only: ``year`` keeps just YYYY, ``full`` wants
YYYY-MM-DD (YYYY when the day is unknown), ``keep`` leaves YYYY, YYYY-MM and YYYY-MM-DD as they are. ORIGINALDATE
always keeps its full date. The pipeline injects the setting as ``date_precision`` (``providers.spec_of``).

Only real calendar dates are converted; ``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD`` and anything unrecognised stay as
they are, without a warning.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .. import tag_formats as F
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param


class Params(BaseModel):
    tags: list[str] = param(["DATE", "ORIGINALDATE"], "list[string]", "Tag", "Tag di data da normalizzare.")
    date_precision: str = Field(
        "keep",
        exclude=True,  # never stored with the rule: it is the global setting
        # run in isolation it changes nothing but the malformed forms; the pipeline injects the global setting
        json_schema_extra={"hidden": True},  # DESIGN 18.17: set in Settings > Formats, not per rule
    )
    placeholder_year_only: bool = param(
        True,
        "bool",
        "Mezzanotte del 1° gennaio = solo anno",
        "Un orario 00:00 del 1° gennaio (come scrivono i negozi quando il giorno è ignoto) diventa solo «YYYY». "
        "Un «YYYY-01-01» senza orario resta com'è.",
    )


def normalize_value(
    value: str, placeholder_year_only: bool = True, tag: str = "ORIGINALDATE", precision: str = "keep"
) -> str:
    """The normalised form of one date value, or ``value`` itself when it is already fine or not a recognised date.
    The tag registry decides (core/tag_formats.py); only DATE honours ``precision``."""
    fmt = F.FORMATS["DATE" if tag.upper() == "DATE" else "ORIGINALDATE"]
    if fmt.is_valid(value, precision):
        return value
    new = fmt.canonical(value, precision, placeholder_year_only)
    return value if new is None else new


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    for t in tracks:
        for tag in params.tags:
            key = T.find_key(t.tags, tag.strip())
            if key is None:
                continue
            new = [normalize_value(v, params.placeholder_year_only, tag, params.date_precision) for v in t.tags[key]]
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
