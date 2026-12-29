"""Read explicit mastering notes. Dates of publication and audio quality are independent."""

import re

from .editions import split_title
from .publication import evidence
from .tags import get_first

_REMASTER = re.compile(r"\b(?:\d{4}\s+)?re-?master(?:ed)?(?:\s+\d{4})?\b", re.I)


def label(tags: dict) -> str:
    explicit = (get_first(tags, "MASTERING") or "").strip()
    date = (get_first(tags, "REMASTERDATE") or "").strip()
    if explicit:
        return explicit if not date or date in explicit else f"{explicit} {date}"
    if date:
        return f"{date} Remaster"
    for text in (get_first(tags, "EDITION"), split_title(get_first(tags, "ALBUM") or "")[1]):
        if text and (match := _REMASTER.search(text)):
            return match.group()
    return ""


def common(rows: list[dict]) -> str | None:
    for key in ("MASTERING", "REMASTERDATE"):
        field = evidence(rows, key)
        if field["sources"] and not field["value"]:
            return None
    labels = {value.casefold(): value for value in map(label, rows)}
    return next(iter(labels.values())) if len(labels) == 1 else None
