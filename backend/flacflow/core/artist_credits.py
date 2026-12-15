"""User-confirmed artist boundaries within one ARTIST or ALBUMARTIST value."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import tags as T

# These are choices in the editor. Punctuation alone never establishes an artist boundary.
_SEPARATOR = re.compile(r"(\s*[,;、，；]\s*|\s+(?:feat\.?|ft\.?|featuring|with|[&＆+/×])\s+)", re.IGNORECASE)


def layout_key(base: str) -> str:
    return f"FLACFLOW_{base}_CREDIT_LAYOUT"


def choices(original: str) -> list[str]:
    return _SEPARATOR.split(original)


def divide(parts: list[str], separators: list[int]) -> list[str]:
    """Keep the chosen separators verbatim and join everything else into artist names."""
    out: list[str] = []
    start = 0
    for i in separators:
        out.extend(("".join(parts[start:i]), parts[i]))
        start = i + 1
    out.append("".join(parts[start:]))
    return out


def valid_separators(parts: list[str], separators: list[int]) -> bool:
    return (
        separators == sorted(set(separators))
        and all(i in range(1, len(parts), 2) for i in separators)
        and all(part.strip() for part in divide(parts, separators)[::2])
    )


def replace_name(original: str, international: str, render: Callable[[str, str], str]) -> str:
    name = original.strip()
    if not name or not international:
        return original
    start = len(original) - len(original.lstrip())
    return original[:start] + render(name, international) + original[start + len(name):]


@dataclass(frozen=True)
class Credit:
    original: str
    separators: list[int]
    international: list[str]

    def render(self, render_name: Callable[[str, str], str]) -> str:
        parts = divide(choices(self.original), self.separators)
        for i, international in enumerate(self.international):
            parts[2 * i] = replace_name(parts[2 * i], international, render_name)
        return "".join(parts)

    @property
    def alternate(self) -> str:
        return self.render(lambda _, international: international)

    def serialized(self) -> str:
        return json.dumps([self.original, self.separators, self.international], ensure_ascii=False)

    def matches(self, international: str) -> bool:
        return self.alternate.strip() == (international or self.original).strip()


def layouts(tags: T.Tags, base: str) -> dict[str, Credit]:
    return decode_layouts(T.get_values(tags, layout_key(base)))


def decode_layouts(values: list[str]) -> dict[str, Credit]:
    out = {}
    for value in values:
        try:
            original, separators, international = json.loads(value)
        except (ValueError, TypeError):
            continue
        if (
            isinstance(original, str)
            and isinstance(separators, list)
            and all(type(i) is int for i in separators)
            and valid_separators(choices(original), separators)
            and isinstance(international, list)
            and len(international) == len(separators) + 1
            and all(isinstance(name, str) for name in international)
        ):
            out[original] = Credit(original, separators, international)
    return out


def _name(value: str) -> str:
    return unicodedata.normalize("NFC", value.strip()).casefold()


def _structured_match(original: str, names: list[str]) -> bool:
    """Recognize boundaries already described by the companion plural tag."""
    parts = choices(original)
    remaining = iter(names)
    wanted = next(remaining)
    start = 0
    for stop in range(1, len(parts), 2):
        if _name("".join(parts[start:stop])) == wanted:
            wanted = next(remaining, "")
            if not wanted:
                return False
            start = stop + 1
    return _name("".join(parts[start:])) == wanted and next(remaining, None) is None


def workspace_credit(tags: T.Tags, base: str) -> tuple[bool, str | None]:
    """Return whether a field has multiple named artists and whether its primary credit needs review."""
    originals = [value for value in T.get_values(tags, base) if value.strip()]
    names = [_name(value) for value in T.get_values(tags, base + "S") if value.strip()]
    multiple_names = len(set(names)) > 1
    if len(originals) != 1:
        return len({_name(value) for value in originals}) > 1 or multiple_names, None
    original = originals[0]
    saved = layouts(tags, base).get(original)
    if saved is not None:
        return bool(saved.separators) or multiple_names, None
    if _name(original) in names or (multiple_names and _structured_match(original, names)):
        return multiple_names, None
    parts = choices(original)
    possible = any(valid_separators(parts, [i]) for i in range(1, len(parts), 2))
    return multiple_names, original if possible else None


def confirmed_credit(original: str, separators: list[int], international: str) -> Credit:
    """Retain aligned translated names when the current alternate has the same boundaries."""
    parts = choices(original)
    names = divide(parts, separators)[::2]
    alternate = choices(international)
    blank = Credit(original, separators, [""] * len(names))
    if not international.strip() or not valid_separators(alternate, separators):
        return blank
    if len(alternate) != len(parts) and separators:
        return blank
    if any(alternate[i] != parts[i] for i in separators):
        return blank
    values = [
        translated.strip() if _name(name) != _name(translated) else ""
        for name, translated in zip(names, divide(alternate, separators)[::2], strict=True)
    ]
    credit = Credit(original, separators, values)
    return credit if credit.matches(international) else blank


def review_rows(tags_by_track: dict[int, T.Tags]) -> list[dict[str, Any]]:
    """Group the stored credit variants so the review can leave any untouched values intact."""
    rows: dict[tuple[str, str, tuple[int, ...], tuple[str, ...]], dict[str, Any]] = {}
    for tid, tags in tags_by_track.items():
        for base in T.INTL_ARTIST_BASES:
            current = T.get_values(tags, base)
            international = T.get_values(tags, base + T.INTL_SUFFIX)
            saved = layouts(tags, base)
            for i, original in enumerate(current):
                if not original.strip():
                    continue
                intl = international[i] if i < len(international) else ""
                layout = saved.get(original)
                if layout and layout.matches(intl):
                    separators, values = layout.separators, layout.international
                else:
                    separators, values = [], [intl if intl.strip() != original.strip() else ""]
                key = (base, original, tuple(separators), tuple(values))
                row = rows.setdefault(key, {
                    "tag": base, "original": original, "parts": choices(original), "separators": separators,
                    "international": values, "track_ids": [],
                })
                if tid not in row["track_ids"]:
                    row["track_ids"].append(tid)
    return list(rows.values())
