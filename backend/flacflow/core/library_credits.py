"""Credit navigation by written name. Names are search keys, not person identifiers."""

import re
from collections.abc import Iterable

from .artist_credits import choices
from .rules.split_feat import DEFAULT_MARKERS, _compile, split_value
from .versions import normalized

ROLES = ("main", "guest", "composer", "performer", "producer", "conductor", "remixer")
ROLE_FIELDS = tuple("credit_" + role for role in ROLES)
_NATIVE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_FEATURE = _compile(DEFAULT_MARKERS)
_PAIR = re.compile(r"^(.+?)\s+\(([^()]+)\)$")


def _translated(first: str, second: str) -> bool:
    return bool(_NATIVE.search(first)) != bool(_NATIVE.search(second))


def _names(tags: dict, field: str) -> Iterable[str]:
    """Only expand compound values with evidence beyond punctuation.

    Keep the displayed credit intact. A Latin/native name pair written in-place,
    or parallel values with an unchanged co-credit, can also be found by part.
    """
    primary = tags.get(field, [])
    for i, value in enumerate(primary):
        source = choices(value)
        for suffix in ("_ORIGINAL", "_INTL"):
            alternatives = tags.get(field + suffix, [])
            if len(primary) != len(alternatives):
                continue
            other = alternatives[i]
            if split := split_value(other, _FEATURE):
                if split.main:
                    yield split.main
                continue
            yield other
            alternate = choices(other)
            if len(source) < 3 or source[1::2] != alternate[1::2]:
                continue
            pairs = list(zip(source[::2], alternate[::2], strict=True))
            if (any(normalized(a) == normalized(b) for a, b in pairs)
                    and any(_translated(a, b) for a, b in pairs)):
                for a, b in pairs:
                    if len(pairs) == 2 and normalized(a) == normalized(b):
                        yield a
                    if _translated(a, b):
                        yield a
                        yield b
        for part in source[::2]:
            match = _PAIR.fullmatch(part)
            if match and _translated(*match.groups()):
                yield from match.groups()
                if len(source) == 3 and not split_value(value, _FEATURE):
                    yield source[2] if part == source[0] else source[0]


def credit_fields(tags: dict, fields: dict) -> dict[str, list[str]]:
    result = {
        "credit_main": [*fields["main_artist"], *_names(tags, "ARTIST"), *_names(tags, "ALBUMARTIST")],
        "credit_guest": fields["guest_artist"],
        **{"credit_" + role: tags.get(role.upper(), []) for role in ROLES[2:]},
    }
    result["credit"] = [name for names in result.values() for name in names]
    return result
