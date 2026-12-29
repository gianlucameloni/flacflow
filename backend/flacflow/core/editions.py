"""Local evidence for edition suggestions. A family key never authorizes a merge."""

import json
import re
import unicodedata

# Only strip an explicit trailing qualifier. Keep years, subtitles and punctuation.
_SUFFIX = re.compile(r"(?:\s*\(([^()]+)\)|\s*\[([^\[\]]+)\]|\s+[-–—]\s+([^-–—]+))\s*$")
_EDITION = re.compile(
    r"(?:(?:\d{4}|\d+(?:st|nd|rd|th)|super|deluxe|expanded|limited|special|standard|"
    r"anniversary|collector['’]?s|japanese|international|mono|stereo|re-?master(?:ed)?|reissue)\s*)+"
    r"(?:edition|version)?", re.I,
)


def split_title(title: str) -> tuple[str, str]:
    match = _SUFFIX.search(title)
    if match:
        name = next(v for v in match.groups() if v).strip()
        base = title[:match.start()].strip()
        if base and _EDITION.fullmatch(name) and not name.isnumeric():
            return base, name
    return title, ""


def family_key(artist: str | None, title: str | None) -> str | None:
    def norm(text: str) -> str:
        return " ".join(unicodedata.normalize("NFKC", text).casefold().split())

    pair = norm(artist or ""), norm(split_title(title or "")[0])
    return json.dumps(pair, ensure_ascii=False) if all(pair) else None
