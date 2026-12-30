"""A global, permissive registry of tag formats (DESIGN 18.17).

``FORMATS[tag]`` is a ``(is_valid, canonical)`` pair of functions of one value. Only values that are CLEARLY
malformed are flagged (a timestamp in DATE, ``3/12`` in TRACKNUMBER, ``true`` in COMPILATION...), never style
choices: ``03`` and ``3`` are both fine, a GENRE has no rule at all. ``canonical`` returns the corrected value, or
None when the value cannot be repaired without guessing (it is then left alone).

DATE depends on the global ``date_precision`` setting (``year`` | ``full`` | ``keep``); ORIGINALDATE always allows
``YYYY``, ``YYYY-MM`` and ``YYYY-MM-DD``. The date parsing lives here; the ``normalize_date`` rule is a thin wrapper.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Any, NamedTuple

from ..i18n import LocalizedValueError, Msg
from . import tags as T
from .rules.compilation import _FALSE, _TRUE
from .rules.split_total import _SPLIT

PRECISIONS = ("year", "full", "keep")
DEFAULT_PRECISION = "year"

if TYPE_CHECKING:
    from sqlmodel import Session

SETTING_DATE_PRECISION = "date_precision"
_PLAIN = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")
_ISO = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d+))?)?(?:Z|[+-]\d{2}(?::?\d{2})?)?",
    re.IGNORECASE,
)
_SEPARATED = re.compile(r"(\d{4})([/.])(\d{2})\2(\d{2})")
_COMPACT = re.compile(r"(\d{4})(\d{2})(\d{2})")


def validate_precision(v: Any) -> str:
    if not isinstance(v, str) or v not in PRECISIONS:
        raise LocalizedValueError(Msg("general.date_precision_invalid"))
    return v


def get_date_precision(session: Session) -> str:
    from .export import profiles as prof

    val = prof.get_setting(session, SETTING_DATE_PRECISION)
    return val if isinstance(val, str) and val in PRECISIONS else DEFAULT_PRECISION


class Format(NamedTuple):
    is_valid: Callable[..., bool]
    canonical: Callable[..., str | None]


# ------------------------------------------------------------------ dates


def _real(y: str, m: str | None, d: str | None) -> bool:
    try:
        date(int(y), int(m or 1), int(d or 1))
    except ValueError:
        return False
    return True


def _parse_date(value: str, placeholder_year_only: bool = True) -> tuple[str, str | None, str | None, bool] | None:
    """``(year, month, day, plain)`` of a recognised date, or None. ``plain`` = already written as YYYY[-MM[-DD]].
    A timestamp at midnight of January 1st is a store's way of saying «year only» and yields just the year."""
    v = value.strip()
    if m := _PLAIN.fullmatch(v):
        y, mo, d = m.groups()
        return (y, mo, d, True) if _real(y, mo, d) else None
    if m := _ISO.fullmatch(v):
        y, mo, d, hh, mi, ss, frac = m.groups()
        if not _real(y, mo, d):
            return None
        midnight = int(hh) == 0 and int(mi) == 0 and int(ss or 0) == 0 and int(frac or 0) == 0
        if placeholder_year_only and midnight and mo == "01" and d == "01":
            return y, None, None, False
        return y, mo, d, False
    if m := _SEPARATED.fullmatch(v):
        y, _, mo, d = m.groups()
        return (y, mo, d, False) if _real(y, mo, d) else None
    if m := _COMPACT.fullmatch(v):
        y, mo, d = m.groups()
        return (y, mo, d, False) if _real(y, mo, d) else None
    return None


def _precision(p: str | None) -> str:
    return p if p in PRECISIONS else DEFAULT_PRECISION


def date_is_valid(value: str, precision: str = DEFAULT_PRECISION) -> bool:
    """DATE: ``year`` -> YYYY; ``full`` -> YYYY or YYYY-MM-DD; ``keep`` -> YYYY, YYYY-MM or YYYY-MM-DD.
    A value that is not a recognised date is not judged (valid): it is not clearly a malformed date."""
    p = _parse_date(value)
    if p is None:
        # A calendar-shaped value is judgeable even if its month or day is impossible.
        return not any(pattern.fullmatch(value.strip()) for pattern in (_PLAIN, _ISO, _SEPARATED, _COMPACT))
    _y, mo, d, plain = p
    if not plain:
        return False
    precision = _precision(precision)
    if precision == "year":
        return mo is None
    if precision == "full":
        return mo is None or d is not None
    return True


def date_canonical(value: str, precision: str = DEFAULT_PRECISION, placeholder_year_only: bool = True) -> str | None:
    p = _parse_date(value, placeholder_year_only)
    if p is None:
        return None
    y, mo, d, _ = p
    precision = _precision(precision)
    if precision == "year" or mo is None:
        return y
    if d is None:
        return None if precision == "full" else f"{y}-{mo}"  # a month alone cannot become a full date
    return f"{y}-{mo}-{d}"


def original_date_is_valid(value: str, precision: str = DEFAULT_PRECISION) -> bool:
    return date_is_valid(value, "keep")


def original_date_canonical(value: str, precision: str = DEFAULT_PRECISION, placeholder_year_only: bool = True) -> str | None:
    return date_canonical(value, "keep", placeholder_year_only)


# ------------------------------------------------------------------ numbers, flags, ids


def _int_is_valid(value: str, precision: str = DEFAULT_PRECISION) -> bool:
    return re.fullmatch(r"\d+", value.strip()) is not None


def _number_canonical(value: str, precision: str = DEFAULT_PRECISION) -> str | None:
    if _int_is_valid(value):
        return value.strip()
    if m := _SPLIT.match(value):  # ``3/12``: the number stays, the total moves (see ``edits_for``)
        return m.group(1)
    return None


def _total_canonical(value: str, precision: str = DEFAULT_PRECISION) -> str | None:
    return value.strip() if _int_is_valid(value) else None


def _flag_is_valid(value: str, precision: str = DEFAULT_PRECISION) -> bool:
    return value.strip() in ("0", "1")


def _flag_canonical(value: str, precision: str = DEFAULT_PRECISION) -> str | None:
    v = value.strip().casefold()
    return "1" if v in _TRUE else "0" if v in _FALSE else None


def _isrc_is_valid(value: str, precision: str = DEFAULT_PRECISION) -> bool:
    return len(value) == 12 and value.isalnum() and value.isascii() and value == value.upper()


def _isrc_canonical(value: str, precision: str = DEFAULT_PRECISION) -> str | None:
    v = re.sub(r"[\s-]", "", value).upper()
    return v if _isrc_is_valid(v) else None


def _ean_ok(digits: str) -> bool:
    d = digits.zfill(13)  # a 12-digit UPC-A is an EAN-13 with a leading zero
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d[:12]))
    return (10 - total % 10) % 10 == int(d[12])


def _barcode_is_valid(value: str, precision: str = DEFAULT_PRECISION) -> bool:
    return _barcode_status(value) == "verified"


def _barcode_status(code: str) -> str:
    if not re.fullmatch(r"[0-9]{12,13}", code) or not code.strip("0"):
        return "format"
    return "verified" if _ean_ok(code) else "checksum"


def barcode_status(sources: dict[str, list[str]]) -> str:
    """Compare equivalent UPC-A and EAN-13 spellings before checking the shared value."""
    codes = {re.sub(r"[\s-]", "", raw) for values in sources.values() for raw in values}
    normalized = {v.zfill(13) if re.fullmatch(r"[0-9]{12,13}", v) else v for v in codes}
    if len(normalized) > 1:
        return "different"
    return _barcode_status(next(iter(normalized), ""))


def _barcode_canonical(value: str, precision: str = DEFAULT_PRECISION) -> str | None:
    v = re.sub(r"[\s-]", "", value)
    return v if _barcode_is_valid(v) else None


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _uuid_is_valid(value: str, precision: str = DEFAULT_PRECISION) -> bool:
    return _UUID.fullmatch(value) is not None


def _uuid_canonical(value: str, precision: str = DEFAULT_PRECISION) -> str | None:
    v = value.strip().strip("{}")
    if re.fullmatch(r"[0-9a-fA-F]{32}", v) or re.fullmatch(r"[0-9a-fA-F-]{36}", v):
        try:
            return str(uuid.UUID(v))
        except ValueError:
            return None
    return None


MUSICBRAINZ_IDS = (
    "MUSICBRAINZ_ALBUMID",
    "MUSICBRAINZ_ARTISTID",
    "MUSICBRAINZ_ALBUMARTISTID",
    "MUSICBRAINZ_TRACKID",
    "MUSICBRAINZ_RELEASETRACKID",
    "MUSICBRAINZ_RELEASEGROUPID",
    "MUSICBRAINZ_WORKID",
)

FORMATS: dict[str, Format] = {
    "DATE": Format(date_is_valid, date_canonical),
    "ORIGINALDATE": Format(original_date_is_valid, original_date_canonical),
    "TRACKNUMBER": Format(_int_is_valid, _number_canonical),
    "DISCNUMBER": Format(_int_is_valid, _number_canonical),
    "TRACKTOTAL": Format(_int_is_valid, _total_canonical),
    "DISCTOTAL": Format(_int_is_valid, _total_canonical),
    "COMPILATION": Format(_flag_is_valid, _flag_canonical),
    "ISRC": Format(_isrc_is_valid, _isrc_canonical),
    "BARCODE": Format(_barcode_is_valid, _barcode_canonical),
    **{k: Format(_uuid_is_valid, _uuid_canonical) for k in MUSICBRAINZ_IDS},
}

_TOTAL_OF = {"TRACKNUMBER": "TRACKTOTAL", "DISCNUMBER": "DISCTOTAL"}
DECISION_TAGS = frozenset({"DATE"})  # the tier of a ``format:TAG`` finding; every other tag is a note


# ------------------------------------------------------------------ whole tags


def _fix_value(tag: str, value: str, precision: str) -> str | None:
    fmt = FORMATS[tag]
    if not value.strip() or fmt.is_valid(value, precision):
        return None
    c = fmt.canonical(value, precision)
    return c if c is not None and c != value else None


def canonical(tag: str, value: str, precision: str = DEFAULT_PRECISION) -> str | None:
    """The value of ``tag`` as it should be written, or None when it is unusable (empty, or malformed and not
    repairable). A tag without a registered format only gets its value stripped."""
    v = (value or "").strip()
    if not v:
        return None
    up = tag.upper()
    fmt = FORMATS.get(up)
    if fmt is None:
        return v
    if up in ("DATE", "ORIGINALDATE") and _parse_date(v) is None:
        return None  # a date field must hold a real date (the validity check does not judge other text)
    if fmt.is_valid(v, precision):
        return v
    return fmt.canonical(v, precision)


def fixes(tags: T.Tags, tag: str, precision: str = DEFAULT_PRECISION) -> list[tuple[str, str]]:
    """``[(value, canonical)]`` of the malformed AND repairable values of ``tag`` in one track's tags."""
    tag = tag.upper()
    key = T.find_key(tags, tag)
    if tag not in FORMATS or key is None:
        return []
    return [(v, c) for v in tags[key] if (c := _fix_value(tag, v, precision)) is not None]


def edits_for(tags: T.Tags, tag: str, precision: str = DEFAULT_PRECISION) -> dict[str, list[str]]:
    """The tag writes that repair ``tag`` on one track (``{}`` when there is nothing to fix). Splitting ``3/12``
    also writes TRACKTOTAL/DISCTOTAL, but never over an existing total (``split_total`` semantics)."""
    tag = tag.upper()
    key = T.find_key(tags, tag)
    if tag not in FORMATS or key is None or not fixes(tags, tag, precision):
        return {}
    out = {key: [_fix_value(tag, v, precision) or v for v in tags[key]]}
    total_key = _TOTAL_OF.get(tag)
    if total_key and not (T.get_first(tags, total_key) or "").strip():
        for v in tags[key]:
            if m := _SPLIT.match(v):
                out[T.find_key(tags, total_key) or total_key] = [m.group(2)]
                break
    return out


def format_items(tag_sets: list[T.Tags], precision: str = DEFAULT_PRECISION) -> list[dict[str, Any]]:
    """The malformed tags of an album: ``{tag, count (tracks), value, fixed}`` (an example), in registry order."""
    out = []
    for tag in FORMATS:
        found = [f for tags in tag_sets if (f := fixes(tags, tag, precision))]
        if found:
            out.append({"tag": tag, "count": len(found), "value": found[0][0][0], "fixed": found[0][0][1]})
    return out
