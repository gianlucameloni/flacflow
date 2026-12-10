"""Composing the international titles into the exported tags and path variables (DESIGN 18.10).

``<BASE>_INTL`` overlay tags hold the international value of ARTIST, ALBUMARTIST, ALBUM and TITLE. A destination
whose ``intl_titles`` option is ``compose`` exports ``intl_format`` (default ``{original} ({international})``)
instead of the original for every field that has an international value different from the original.
"""

from __future__ import annotations

import unicodedata

from ..i18n import LocalizedValueError, Msg
from . import tags as T

DEFAULT_FORMAT = "{original} ({international})"
SETTING_FORMAT = "intl_format"
MODES = ("off", "compose")


def validate_format(fmt: object) -> str:
    if (
        not isinstance(fmt, str)
        or "{original}" not in fmt
        or "{international}" not in fmt
        or len(fmt) > 200
        or "\n" in fmt
        or "\x00" in fmt
    ):
        raise LocalizedValueError(Msg("intl.format_invalid"))
    return fmt


def _key(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold().strip()


def same(a: str, b: str) -> bool:
    """Equal ignoring case and Unicode normalization form."""
    return _key(a) == _key(b)


def _compose_value(original: str, intl: str | None, fmt: str) -> str:
    if not intl or not intl.strip() or same(intl, original):
        return original
    return fmt.replace("{original}", original).replace("{international}", intl.strip())


def compose_tags(tags: T.Tags, mode: str, fmt: str = DEFAULT_FORMAT) -> T.Tags:
    """A copy of ``tags`` with the base tags composed; unchanged when ``mode`` is not ``compose``.

    Multi-value tags are composed value by value with the ``*_INTL`` value at the same index.
    The ``*_INTL`` tags themselves stay in the result (they are never written, see ``T.writable``).
    """
    out = {k: list(v) for k, v in tags.items()}
    if mode != "compose":
        return out
    for base in T.INTL_BASES:
        bk = T.find_key(out, base)
        if bk is None:
            continue
        intl = T.get_values(tags, base + T.INTL_SUFFIX)
        if not any(i.strip() for i in intl):
            continue
        out[bk] = [_compose_value(v, intl[i] if i < len(intl) else None, fmt) for i, v in enumerate(out[bk])]
    return out
