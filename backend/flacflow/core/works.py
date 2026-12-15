"""Conservative title composition and splitting for works, movements and score cues."""

from __future__ import annotations

import re

from . import tags as T

# Accept decimal numbers and canonical Roman numerals I–XCIX. No inference from track order.
_NUMBER = r"(?:[0-9]{1,3}|(?=[LXVI])(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))"
_TITLE = re.compile(rf"([^:\n]+): ({_NUMBER})\. ([^:\n]+)")
_PREFIX = re.compile(rf"(?:{_NUMBER})\.\s+")


def split_title(tags: T.Tags) -> T.Tags:
    """Only split a single explicit title when all three target fields are absent."""
    titles = T.get_values(tags, "TITLE")
    if len(titles) != 1 or any(T.find_key(tags, key) is not None for key in ("WORK", "MOVEMENT", "MOVEMENTNUMBER")):
        return tags
    match = _TITLE.fullmatch(titles[0].strip())
    if not match:
        return tags
    work, number, movement = (v.strip() for v in match.groups())
    if not work or not movement or (number.isdecimal() and not int(number)) or _PREFIX.match(movement):
        return tags
    return {**tags, "WORK": [work], "MOVEMENTNUMBER": [number], "MOVEMENT": [movement]}


def project_title(tags: T.Tags) -> T.Tags:
    """Compose the destination TITLE while preserving the original structured fields."""
    work = T.get_values(tags, "WORK")
    movement = T.get_values(tags, "MOVEMENT")
    numbers = T.get_values(tags, "MOVEMENTNUMBER")
    if len(work) != 1 or len(movement) != 1 or len(numbers) > 1:
        return tags
    name, part = work[0].strip(), movement[0].strip()
    if not name or not part or part.casefold().startswith(name.casefold() + ":"):
        return tags
    number = numbers[0].strip() if numbers else ""
    if number and not _PREFIX.match(part):
        part = f"{number}. {part}"
    return T.set_values(tags, "TITLE", [f"{name}: {part}"])
