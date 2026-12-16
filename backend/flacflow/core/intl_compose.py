"""Compose international titles for path variables and select the tags to write at export."""

from __future__ import annotations

import unicodedata
from itertools import zip_longest
from typing import Literal

from ..i18n import LocalizedValueError, Msg
from . import artist_credits as credits
from . import tags as T

DEFAULT_FORMAT = "{original} ({international})"
SETTING_FORMAT = "intl_format"
IntlMode = Literal[
    "off", "keep", "off_both",
    "intl", "intl_keep", "intl_both",
    "compose", "compose_keep", "compose_both",
]
COMPOSE_MODES = ("compose", "compose_keep", "compose_both")
INTERNATIONAL_MODES = ("intl", "intl_keep", "intl_both")
KEEP_MODES = ("keep", "compose_keep", "off_both", "intl_both", "compose_both")
ORIGINAL_MODES = ("intl_keep", "off_both", "intl_both", "compose_both")
LEGACY_MODES = ("off", "keep", "compose", "compose_keep")


class OriginalTagConflict(LocalizedValueError):
    pass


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


def same_variant(base: str, original: str, alternate: str) -> bool:
    """An explicit TITLE_INTL can select the catalog's capitalization even for a Latin title."""
    if base == "TITLE":
        return unicodedata.normalize("NFC", original.strip()) == unicodedata.normalize("NFC", alternate.strip())
    return same(original, alternate)


def _compose_value(original: str, intl: str | None, fmt: str) -> str:
    if not intl or not intl.strip() or same(intl, original):
        return original
    return fmt.replace("{original}", original).replace("{international}", intl.strip())


def primary_tags(tags: T.Tags, mode: IntlMode, fmt: str = DEFAULT_FORMAT) -> T.Tags:
    """Set the primary names while retaining ``*_INTL`` for explicit template variables."""
    tags = T.paired_alternatives(tags)
    if mode in INTERNATIONAL_MODES:
        out = {k: list(v) for k, v in tags.items()}
        for base in T.INTL_BASES:
            intl = T.get_values(tags, base + T.INTL_SUFFIX)
            if not any(value.strip() for value in intl):
                continue
            key = T.find_key(tags, base) or base
            original = T.get_values(tags, base)
            out[key] = [
                value if not translated.strip() or same_variant(base, value, translated) else translated.strip()
                for value, translated in zip_longest(original, intl, fillvalue="")
            ]
        return out
    return compose_tags(tags, mode, fmt)


def compose_tags(tags: T.Tags, mode: IntlMode, fmt: str = DEFAULT_FORMAT) -> T.Tags:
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
            layout = credits.occurrence(layouts, original, i)
            if base == "TITLE" and same(original, value) and not same_variant(base, original, value):
                # Render a spelling choice once, without appending a duplicate in parentheses.
                values.append(value.strip())
            elif layout and layout.matches(value):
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


def _original_backups(tags: T.Tags, mode: IntlMode) -> dict[str, list[str]]:
    if mode not in ORIGINAL_MODES:
        return {}
    backups = {}
    for base in T.INTL_BASES:
        originals = T.get_values(tags, base)
        international = T.get_values(tags, base + T.INTL_SUFFIX)
        pairs = zip(originals, international, strict=False)
        if any(alt.strip() and not same_variant(base, original, alt) for original, alt in pairs):
            backups[base + T.ORIGINAL_SUFFIX] = originals
    return backups


def original_conflicts(tags: T.Tags, mode: IntlMode) -> list[Msg]:
    """Report existing original tags that differ from the originals the mode would write."""
    return [
        Msg("intl.original_conflict", key=key)
        for key, original in _original_backups(tags, mode).items()
        if T.find_key(tags, key) is not None and T.get_values(tags, key) != original
    ]


def export_tags(tags: T.Tags, mode: IntlMode, fmt: str) -> T.Tags:
    """Apply the destination's primary names and separate tag choices to the overlay."""
    tags = T.paired_alternatives(tags)
    errors = original_conflicts(tags, mode)
    if errors:
        raise OriginalTagConflict(errors[0])
    out = writable_titles(primary_tags(tags, mode, fmt), mode)
    for key, original in _original_backups(tags, mode).items():
        if T.find_key(tags, key) is None:
            out[key] = original
    return out


def source_names(tags: T.Tags, mode: IntlMode, fmt: str) -> T.Tags:
    """Recover original names from a processed FLAC when its export profile identifies them."""
    if mode not in ORIGINAL_MODES or mode == "off_both":
        return tags
    restored = dict(tags)
    for base in T.INTL_BASES:
        key = T.find_key(tags, base)
        originals = T.get_values(tags, base + T.ORIGINAL_SUFFIX)
        if key is None or not originals or originals == tags[key]:
            continue
        intl_key = base + T.INTL_SUFFIX
        international = T.get_values(tags, intl_key)
        artist = base in T.INTL_ARTIST_BASES
        names = T.get_values(tags, base + "S") if artist else []
        list_credit = len(names) == len(originals) > 1 and tags[key] == [T.artist_credit(names)]
        candidate = {base: originals, intl_key: international or (names if list_credit else tags[key])}
        primary = primary_tags(candidate, mode, fmt)[base]
        joined = artist and len(primary) > 1 and tags[key] == [T.artist_credit(primary)]
        if (international or mode == "intl_keep") and (primary == tags[key] or joined):
            restored[key] = originals
            if not international:
                restored[intl_key] = candidate[intl_key]
            if list_credit and primary == names:
                restored[T.find_key(tags, base + "S") or base + "S"] = originals
    return restored if restored != tags else tags
