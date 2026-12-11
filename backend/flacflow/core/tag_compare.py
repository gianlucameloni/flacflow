"""Does a value that is already in the tags probably disagree with the matched online release? (DESIGN 18.19)

A *warning* engine, used only when the user asks (validate mode of the online fill): it never changes anything and it
is built to stay silent when in doubt. Both values go through ``tag_formats.canonical`` where a format exists, then a
folded form (NFKC, casefold, diacritics and punctuation removed, ``&`` = ``and``, guests and edition qualifiers cut).
Per tag: ``DATE`` is compared at the coarser precision (year vs full date = years) and flagged only when the year
differs AND it is not the album's original year (a reissue is legitimate); ``ORIGINALDATE`` compares years;
``TRACKTOTAL``/``DISCTOTAL`` are numbers; ``ALBUMARTIST``/``LABEL`` are folded text. ``GENRE`` (taste) and the names
(``TITLE``/``ARTIST``/``ALBUM``, the international titles review covers those) are never compared. A remote value that
is missing is never a difference.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from . import tag_formats
from .intl_titles import _QUALIFIER
from .rules.split_feat import DEFAULT_MARKERS, _compile, split_value
from .scripts import is_latin_script

COMPARED = ("DATE", "ORIGINALDATE", "ALBUMARTIST", "LABEL", "TRACKTOTAL", "DISCTOTAL")
DATE_TAGS = ("DATE", "ORIGINALDATE")
NUMBER_TAGS = ("TRACKTOTAL", "DISCTOTAL")

_FEAT = _compile(DEFAULT_MARKERS)
_FEAT_TAIL = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)(?:\s.*)?$", re.IGNORECASE)
_EDITION_WORDS = (
    r"(?:re-?master(?:ed)?|re-?issue[d]?|deluxe|expanded|anniversary|special|limited|collector'?s?|bonus|japan(?:ese)?|"
    r"international|standard|edition|version|mix|mono|stereo|\d{4}|\d+(?:st|nd|rd|th))"
)
_EDITION_BRACKET = re.compile(rf"\s*[(\[]\s*{_EDITION_WORDS}(?:[\s,./-]+{_EDITION_WORDS})*\s*[)\]]\s*$", re.IGNORECASE)
_EDITION_DASH = re.compile(rf"\s+[-–—]\s+{_EDITION_WORDS}(?:[\s,./-]+{_EDITION_WORDS})*\s*$", re.IGNORECASE)
_PUNCT = re.compile(r"[^\w\s]|_")
_LABEL_TAIL = re.compile(r"\s(?:records?|recordings?|music|entertainment|ltd|limited|inc|llc|gmbh|co|company|label)$")
_YEAR = re.compile(r"\d{4}")


def fold(value: str) -> str:
    """The comparable form of a text: equal folds are the same name for the purpose of a warning."""
    s = unicodedata.normalize("NFKC", value or "")
    for _ in range(3):  # "Night (Deluxe Edition) [2011 Remaster]": peel qualifiers from the end
        before = s
        s = _EDITION_BRACKET.sub("", _EDITION_DASH.sub("", _QUALIFIER.sub("", s))).strip()
        if s == before:
            break
    split = split_value(s, _FEAT)
    s = split.main if split else s
    s = _FEAT_TAIL.sub("", s)
    s = s.replace("&", " and ").replace("＆", " and ")
    s = unicodedata.normalize("NFKD", s.casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = _PUNCT.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s.startswith("the ") and len(s) > 4:
        s = s[4:]
    return s


def _label_key(value: str) -> str:
    s = fold(value)
    while (m := _LABEL_TAIL.search(s)) and s != m.group(0).strip():
        s = s[: m.start()].strip()
    return s


def year_of(value: str) -> int | None:
    m = _YEAR.match(unicodedata.normalize("NFKC", value or "").strip())
    return int(m.group(0)) if m else None


def number_of(value: str) -> int | None:
    v = (value or "").strip()
    return int(v) if re.fullmatch(r"\d{1,4}", v) else None


def key_of(tag: str, value: str, precision: str = tag_formats.DEFAULT_PRECISION) -> str | None:
    """The comparison key of one value (None: unusable, so never compared). Two values with the same key agree."""
    up = tag.upper()
    c = tag_formats.canonical(up, value, precision)
    if c is None:
        return None
    if up in DATE_TAGS:
        y = year_of(c)
        return str(y) if y is not None else None
    if up in NUMBER_TAGS:
        n = number_of(c)
        return str(n) if n is not None else None
    k = _label_key(c) if up == "LABEL" else fold(c)
    return k or None


@dataclass(frozen=True)
class Diff:
    tag: str
    reason: str  # year_differs | value_differs | count_differs
    severity: str  # info | warn


def _joined(values: list[str]) -> str:
    return " and ".join(v for v in values if v.strip())


def _script(value: str) -> str | None:
    """``latin`` / ``other`` (CJK, Cyrillic, Greek...), None when the text has no letters."""
    if not any(c.isalpha() for c in value or ""):
        return None
    return "latin" if is_latin_script(value) else "other"


def compare(
    tag: str,
    current: list[str],
    remote: str,
    precision: str = tag_formats.DEFAULT_PRECISION,
    original_years: frozenset[int] = frozenset(),
    intl: list[str] | None = None,
) -> Diff | None:
    """``Diff`` when the present ``current`` values (one track's) probably disagree with the ``remote`` one, else None.
    ``original_years``: the album's original years (local and remote ORIGINALDATE), a reissue of those is fine.
    ``intl``: the track's ``<TAG>_INTL`` values (the Latin form of a CJK name): a match with one is equal. A text
    tag whose script differs from the remote one (CJK local, Latin remote) is never reported: it is not a mistake."""
    up = tag.upper()
    present = [v for v in current if v.strip()]
    if up not in COMPARED or not present or not (remote or "").strip():
        return None  # not a compared tag; nothing present to judge; a missing remote value is never a difference
    want = key_of(up, remote, precision)
    if want is None:
        return None
    if up in DATE_TAGS:
        years = [y for v in present if (y := year_of(v)) is not None and tag_formats.canonical(up, v, "keep")]
        if not years or any(str(y) == want for y in years):
            return None  # equal at the coarser precision (or nothing readable to judge)
        if up == "DATE" and any(y in original_years for y in years):
            return None  # a reissue of the original year
        gap = min(abs(y - int(want)) for y in years)
        return Diff(up, "year_differs", "info" if gap <= 1 else "warn")
    if up in NUMBER_TAGS:
        nums = [k for v in present if (k := key_of(up, v)) is not None]
        return None if not nums or want in nums else Diff(up, "count_differs", "warn")
    keys = [k for v in present if (k := key_of(up, v))]
    if not keys:
        return None
    keys += [k for v in intl or [] if v.strip() and (k := key_of(up, v))]
    rs = _script(remote)
    if rs is not None and any(sc is not None and sc != rs for v in present if (sc := _script(v))):
        return None  # another script (the Latin form is kept apart in *_INTL): not comparable
    joined = key_of(up, _joined(present))
    if want in keys or want == joined:
        return None
    return Diff(up, "value_differs", "info")
