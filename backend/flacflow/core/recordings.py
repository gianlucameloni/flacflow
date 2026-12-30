"""One-to-one evidence for comparing track lists. Never edits the supplied tags."""

import re
from collections import defaultdict
from dataclasses import dataclass

from . import external_ids, tag_formats, tags
from .versions import normalized


@dataclass(frozen=True)
class Recording:
    id: int
    audio: str | None
    ids: dict[str, str]
    invalid: bool
    titles: frozenset[str]
    position: tuple[int, int | None]
    duration: float


def recording(item: dict, audio: str | None) -> Recording:
    values = item["tags"]
    names = {normalized(item["title"])}
    for key in ("TITLE_INTL", "TITLE_ORIGINAL"):
        names.update(normalized(v) for v in tags.get_values(values, key))
    ids, invalid = identifiers(values)
    return Recording(
        item["id"],
        audio,
        ids,
        invalid,
        frozenset(names - {""}),
        (item["disc"], item["number"]),
        item["duration"] or 0,
    )


def identifiers(values: dict) -> tuple[dict[str, str], bool]:
    ids = {}
    invalid = False
    for key in ("MUSICBRAINZ_TRACKID", "ISRC"):
        raw = [v for v in tags.get_values(values, key) if v.strip()]
        if key == "ISRC":
            aliases = [v for v in tags.get_values(values, "QOBUZ_TRACK_ISRC") if v.strip()]
            if not raw:
                raw = aliases
            elif aliases and (len(aliases) > 1 or tag_formats.canonical(key, aliases[0]) != tag_formats.canonical(key, raw[0])):
                invalid = True
        if not raw:
            continue
        value = tag_formats.canonical(key, raw[0])
        if (
            len(raw) != 1
            or not value
            or (key == "ISRC" and not re.fullmatch("[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", value))
        ):
            invalid = True
        else:
            ids[key] = value.casefold()
    for field, (service, scope, _) in external_ids.REGISTRY.items():
        if scope == "track" and (
            value := external_ids.key(field, external_ids.single(values, field))
        ):
            ids[service + ":track"] = value
    return ids, invalid


def _keys(row: Recording, kind: str) -> set:
    if kind == "audio":
        return {row.audio} if row.audio else set()
    if kind == "provider":
        return {v for k, v in row.ids.items() if k.endswith(":track")}
    if kind == "title":
        return set(row.titles)
    if kind == "metadata":
        return {(row.position, name) for name in row.titles} if row.position[1] else set()
    return {row.ids[kind]} if kind in row.ids else set()


def _index(rows, kind):
    result = defaultdict(list)
    for row in rows:
        for key in _keys(row, kind):
            result[key].append(row)
    return result


def align(left: list[Recording], right: list[Recording]) -> dict[int, tuple[int | None, str]]:
    """Reserve strong matches globally. Ties cannot be broken by input order or weaker clues."""
    result = {}
    reserved = set()
    for kind in ("audio", "MUSICBRAINZ_TRACKID", "ISRC", "provider", "metadata"):
        a = _index(left, kind)
        b = _index(right, kind)
        if kind == "audio":
            # Repeated silence or intros may share PCM. Use a unique title if numbering is missing.
            for key in a.keys() & b.keys():
                if len(a[key]) == len(b[key]) == 1:
                    continue
                tie = "metadata" if all(t.position[1] for t in a[key] + b[key]) else "title"
                x, y = _index(a[key], tie), _index(b[key], tie)
                for row in a[key]:
                    keys = _keys(row, tie) & y.keys()
                    candidates = {y[k][0].id for k in keys if len(y[k]) == 1}
                    if len(candidates) != 1 or any(len(y[k]) != 1 for k in keys):
                        continue
                    target = y[next(iter(keys))][0]
                    if any(
                        k in x and (len(x[k]) != 1 or x[k][0] != row)
                        for k in _keys(target, tie)
                    ):
                        continue
                    result[row.id] = (target.id, "audio")
                    reserved.add(target.id)
        disambiguated = reserved.copy()
        for row in left:
            if row.id in result:
                continue
            keys = _keys(row, kind) & b.keys()
            if not keys:
                continue
            if kind == "audio" and all(t.id in disambiguated for k in keys for t in b[k]):
                continue
            other = b[next(iter(keys))][0]
            ambiguous = (
                other.id in reserved
                or any(len(a[k]) != 1 or len(b[k]) != 1 or b[k][0] != other for k in keys)
                or any(k in a and (len(a[k]) != 1 or a[k][0] != row) for k in _keys(other, kind))
            )
            conflict = (
                row.invalid
                or other.invalid
                or any(
                    row.ids[k] != other.ids[k]
                    for k in row.ids.keys() & other.ids.keys()
                    if kind == "metadata" or not k.endswith(":track")
                )
            )
            if (
                kind == "metadata"
                and row.duration
                and other.duration
                and abs(row.duration - other.duration) > 2
            ):
                conflict = True
            if ambiguous or (kind != "audio" and conflict):
                result[row.id] = (None, "uncertain")
                reserved.update(item.id for key in keys for item in b[key])
                continue
            result[row.id] = (other.id, kind)
            reserved.add(other.id)
    return result
