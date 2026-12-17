"""User-confirmed artist boundaries within one ARTIST or ALBUMARTIST value."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import tags as T
from .intl_style import same_spelling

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
    # Version 2 preserves even user-defined join phrases. Only repeated equal
    # primary values require an occurrence index. Old three-item layouts remain valid.
    segments: list[str] | None = None
    occurrence: int | None = None

    @property
    def parts(self) -> list[str]:
        return list(self.segments) if self.segments else divide(choices(self.original), self.separators)

    def render(self, render_name: Callable[[str, str], str]) -> str:
        parts = self.parts
        for i, international in enumerate(self.international):
            parts[2 * i] = replace_name(parts[2 * i], international, render_name)
        return "".join(parts)

    @property
    def alternate(self) -> str:
        return self.render(lambda _, international: international)

    def serialized(self) -> str:
        if self.segments is not None:
            return json.dumps({"v": 2, "parts": self.segments, "intl": self.international,
                               "occurrence": self.occurrence}, ensure_ascii=False)
        return json.dumps([self.original, self.separators, self.international], ensure_ascii=False)

    def matches(self, international: str) -> bool:
        return self.alternate.strip() == (international or self.original).strip()


def layouts(tags: T.Tags, base: str) -> dict[str, Credit]:
    return decode_layouts(T.get_values(tags, layout_key(base)))


def _occurrence_key(original: str, index: int) -> str:
    return f"{index}\0{original}"


def occurrence(saved: dict[str, Credit], original: str, index: int) -> Credit | None:
    return saved.get(_occurrence_key(original, index), saved.get(original))


def manual(parts: list[str], variants: list[str], index: int | None = None) -> Credit:
    original = "".join(parts)
    # Keep offsets in the legacy tokenization wherever it represents the split.
    tokens = choices(original)
    offsets = {}
    end = 0
    for i, part in enumerate(tokens):
        if i % 2:
            offsets[end, part] = i
        end += len(part)
    boundaries = []
    end = 0
    for i, part in enumerate(parts):
        if i % 2 and (end, part) in offsets:
            boundaries.append(offsets[end, part])
        end += len(part)
    if divide(tokens, boundaries) != parts:
        boundaries = []
    return Credit(original, boundaries, variants, parts, index)


def decode_layouts(values: list[str]) -> dict[str, Credit]:
    out = {}
    for value in values:
        try:
            raw = json.loads(value)
            if isinstance(raw, dict):
                parts, variants, index = raw.get("parts"), raw.get("intl"), raw.get("occurrence")
                if (
                    raw.get("v") == 2 and isinstance(parts, list) and isinstance(variants, list)
                    and len(parts) == len(variants) * 2 - 1 and len(variants) <= 128
                    and all(isinstance(part, str) and part for part in parts)
                    and all(part.strip() for part in parts[::2]) and all(isinstance(v, str) for v in variants)
                    and (index is None or (type(index) is int and index >= 0))
                ):
                    item = manual(parts, variants, index)
                    out[item.original if index is None else _occurrence_key(item.original, index)] = item
                continue
            original, separators, international = raw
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
        return len(saved.parts) > 1 or multiple_names, None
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
        translated.strip() if not same_spelling(name, translated) else ""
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
                layout = occurrence(saved, original, i)
                if layout and layout.matches(intl) and len(layout.international) == len(layout.separators) + 1:
                    separators, values = layout.separators, layout.international
                else:
                    separators, values = [], [intl if intl.strip() != original.strip() else ""]
                key = (base, original, tuple(separators), tuple(values))
                row = rows.setdefault(key, {
                    "tag": base, "original": original, "parts": choices(original), "separators": separators,
                    "international": values, "track_ids": [],
                })
                if sum(association_key(name) == association_key(original) for name in current) > 1:
                    row["ambiguous"] = True
                if tid not in row["track_ids"]:
                    row["track_ids"].append(tid)
    return list(rows.values())


def association_key(value: str) -> str:
    """Conservative equality for a credit, preserving punctuation, roles and order."""
    return _name(re.sub(r"[^\S\r\n]+", " ", value))


def realign(before: T.Tags, after: T.Tags) -> T.Tags:
    """Carry each variant only to its unique subject, including confirmed join phrases."""
    for base in T.INTL_BASES:
        key = base + T.INTL_SUFFIX
        old, new = T.get_values(before, base), T.get_values(after, base)
        alternatives = T.get_values(before, key)
        if old == new or alternatives != T.get_values(after, key):
            continue
        # A simultaneous explicit correction can keep an unchanged translation.
        # Its new confirmed layout already describes the corrected primary.
        if (base in T.INTL_ARTIST_BASES and T.get_values(before, layout_key(base)) != T.get_values(after, layout_key(base))
                and any(c.segments for c in layouts(after, base).values())):
            continue
        saved = layouts(before, base) if base in T.INTL_ARTIST_BASES else {}
        if not alternatives and not saved:
            continue
        old_keys, new_keys = [association_key(v) for v in old], [association_key(v) for v in new]
        known = {k: i for i, k in enumerate(old_keys) if k and old_keys.count(k) == 1 and new_keys.count(k) == 1}
        values, updated = [], []
        for original, normalized in zip(new, new_keys, strict=True):
            index = known.get(normalized)
            alt = alternatives[index] if index is not None and index < len(alternatives) else ""
            layout = saved.get(old[index]) if index is not None else None
            if layout and layout.original == original:
                updated.append(layout.serialized())
            elif layout and len(layout.international) == len(layout.separators) + 1 and valid_separators(
                choices(original), layout.separators,
            ):
                mapped = Credit(original, layout.separators, layout.international)
                updated.append(mapped.serialized())
                if layout.matches(alt) and alt:
                    alt = mapped.alternate
            values.append(alt)
        while values and not values[-1]:
            values.pop()
        after = T.set_values(after, key, values)
        if saved and T.get_values(before, layout_key(base)) == T.get_values(after, layout_key(base)):
            after = T.set_values(after, layout_key(base), updated)
    return after
