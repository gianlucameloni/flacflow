"""Spelling comparisons for explicit international variants, separate from identity matching."""

import unicodedata

_TYPOGRAPHY = str.maketrans({
    "’": "'", "‘": "'", "“": '"', "”": '"', "‐": "-", "‑": "-", "，": ",", "：": ":",
})


def same_spelling(a: str, b: str) -> bool:
    return unicodedata.normalize("NFC", a.strip()) == unicodedata.normalize("NFC", b.strip())


def _style(value: str) -> str:
    return "".join(unicodedata.normalize("NFC", value).translate(_TYPOGRAPHY).lower().split())


def editorial_variant(original: str, alternate: str) -> bool:
    """Allow spacing, letter case and glyph variants. Keep punctuation, accents and version markers."""
    return bool(alternate.strip()) and not same_spelling(original, alternate) and _style(original) == _style(alternate)
