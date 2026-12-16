"""Writing-system helpers for the international titles (DESIGN 18.10): offline and deterministic."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from ..i18n import Msg
from . import artist_credits
from . import tags as T

# Han (and the extension blocks / compatibility ideographs), Hiragana, Katakana (incl. halfwidth), Hangul
_CJK = re.compile(
    "["
    "ᄀ-ᇿ぀-ヿ㄰-㆏ㇰ-ㇿ㐀-䶿一-鿿"
    "가-힯豈-﫿ｦ-ﾟ"
    "\U00020000-\U0002fa1f"
    "]"
)

# the tags the finding looks at (each one has a sibling ``<TAG>_INTL`` for its international value)
FIELDS = T.INTL_BASES


def has_cjk(text: str | None) -> bool:
    """True when the text contains Han, Hiragana/Katakana or Hangul characters."""
    return bool(text) and _CJK.search(text or "") is not None


def is_latin_script(text: str | None) -> bool:
    """True when the text has at least one letter and every letter is Latin (digits, punctuation, spaces ok)."""
    letters = [c for c in text or "" if c.isalpha()]
    if not letters:
        return False
    for c in letters:
        try:
            if not unicodedata.name(c).startswith("LATIN"):
                return False
        except ValueError:
            return False
    return True


def _tags_of(item: Any) -> T.Tags:
    return item if isinstance(item, dict) else item.current_tags


def intl_finding(album_tracks: Iterable[Any]) -> dict[str, Any] | None:
    """The NOTE-tier finding "Titles in original script" for one album, or ``None``.

    ``album_tracks`` are the tracks of the album (objects with ``current_tags``) or plain tag dicts. It fires
    when some track has CJK text in ARTIST, ALBUMARTIST, ALBUM or TITLE and no international value
    (``<TAG>_INTL``) for that field yet.
    """
    for item in album_tracks:
        tags = _tags_of(item)
        for base in FIELDS:
            alternatives = T.get_values(tags, base + T.INTL_SUFFIX)
            layouts = artist_credits.layouts(tags, base) if base in T.INTL_ARTIST_BASES else {}
            for i, v in enumerate(T.get_values(tags, base)):
                if not has_cjk(v):
                    continue
                alternate = alternatives[i] if i < len(alternatives) else ""
                layout = layouts.get(v)
                if layout and layout.matches(alternate) and layout.separators:
                    names = artist_credits.divide(artist_credits.choices(v), layout.separators)[::2]
                    if all(not has_cjk(name) or alt.strip() for name, alt in zip(names, layout.international, strict=True)):
                        continue
                elif alternate.strip() and artist_credits.association_key(v) != artist_credits.association_key(alternate):
                    continue
                return {
                    "key": "intl_titles",
                    "tier": "note",
                    "message": Msg("intl.finding"),
                    "action": {"type": "review", "review_kind": "intl_titles", "label": Msg("intl.review_label")},
                }
    return None
