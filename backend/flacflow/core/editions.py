"""Local evidence for edition suggestions. A family key never authorizes a merge."""

import json
import re
import unicodedata

# Exact phrases only. A bare title or an unmarked subtitle stays intact.
EXTRA_LABELS = (
    "Complete Works", "Complete Edition", "Definitive Edition", "Ultimate Edition",
    "Extended Edition", "Platinum Edition", "Tour Edition", "Director's Cut",
    "Bonus Track Version", "Bonus Track Edition", "Special Deluxe Edition",
    "Collector's Edition", "Expanded Version", "Deluxe Version",
)


def label_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().replace("’", "'").split())


_BUILTINS = frozenset(map(label_key, EXTRA_LABELS))


# Only strip an explicit trailing qualifier. Keep years, subtitles and punctuation.
_SUFFIX = re.compile(r"(?:\s*\(([^()]+)\)|\s*\[([^\[\]]+)\]|\s+[-–—]\s+((?:(?!\s[-–—]\s)[^()\[\]])+))\s*$")
_EDITION = re.compile(
    r"(?:(?:\d{4}|\d+(?:st|nd|rd|th)|super|deluxe|expanded|limited|special|standard|"
    r"anniversary|collector['’]?s|japanese|international|mono|stereo|re-?master(?:ed)?|reissue)\s*)+"
    r"(?:edition|version)?", re.I,
)


def split_title(title: str, custom: tuple[str, ...] = ()) -> tuple[str, str]:
    match = _SUFFIX.search(title)
    if match:
        name = next(v for v in match.groups() if v).strip()
        base = title[:match.start()].strip()
        key = label_key(name)
        if base and not name.isnumeric() and (
            _EDITION.fullmatch(name) or key in _BUILTINS or any(label_key(v) == key for v in custom)
        ):
            return base, name
    return title, ""


def family_key(artist: str | None, title: str | None) -> str | None:
    def norm(text: str) -> str:
        return " ".join(unicodedata.normalize("NFKC", text).casefold().split())

    pair = norm(artist or ""), norm(split_title(title or "")[0])
    return json.dumps(pair, ensure_ascii=False) if all(pair) else None
