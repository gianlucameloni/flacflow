"""Compose international titles for path variables and select the tags to write at export."""

from __future__ import annotations

import unicodedata
from typing import Literal

from ..i18n import LocalizedValueError, Msg
from . import artist_credits as credits
from . import tags as T

DEFAULT_FORMAT = "{original} ({international})"
SETTING_FORMAT = "intl_format"
IntlMode = Literal["off", "compose", "keep", "compose_keep"]
COMPOSE_MODES = ("compose", "compose_keep")
KEEP_MODES = ("keep", "compose_keep")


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
    """Compose the base tags when requested and retain ``*_INTL`` for explicit template variables.

    Multi-value tags are composed value by value with the ``*_INTL`` value at the same index.
    """
    out = {k: list(v) for k, v in tags.items()}
    if mode not in COMPOSE_MODES:
        return out
    for base in T.INTL_BASES:
        bk = T.find_key(out, base)
        if bk is None:
            continue
        intl = T.get_values(tags, base + T.INTL_SUFFIX)
        if not any(i.strip() for i in intl):
            continue
        layouts = credits.layouts(tags, base) if base in T.INTL_ARTIST_BASES else {}
        values = []
        for i, original in enumerate(out[bk]):
            value = intl[i] if i < len(intl) else ""
            layout = layouts.get(original)
            if layout and layout.matches(value):
                values.append(layout.render(lambda name, translation: _compose_value(name, translation, fmt)))
            else:
                values.append(_compose_value(original, value, fmt))
        out[bk] = values
    return out


def writable_titles(tags: T.Tags, mode: IntlMode) -> T.Tags:
    """Include the separate international tags only for destinations that request them."""
    if mode in KEEP_MODES:
        return tags
    return {k: v for k, v in tags.items() if not T.is_intl_key(k)}


def export_tags(tags: T.Tags, mode: IntlMode, fmt: str) -> T.Tags:
    """Apply both parts of the destination's international title mode to the overlay."""
    return writable_titles(compose_tags(tags, mode, fmt), mode)
