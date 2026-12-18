"""Album-local artist identities. Only submitted occurrences become overlay changes."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel, Field, PrivateAttr, StrictInt, model_validator

from ..db.models import Track
from ..i18n import fail
from . import artist_credits as credits
from . import overlay, tag_formats
from . import tags as T
from .artist_credits import association_key as key
from .intl_style import editorial_variant, same_spelling


class CreditEdit(BaseModel):
    tag: Literal["ARTIST", "ALBUMARTIST"]
    track_ids: list[StrictInt] = Field(min_length=1)
    original: str
    index: StrictInt = Field(ge=0)
    names: list[str] = Field(min_length=1, max_length=128)
    joins: list[str] = Field(max_length=127)
    international: list[str] = Field(max_length=128)
    replace_plural: bool = False
    variant_sources: list[str | None] | None = Field(default=None, max_length=128)
    _evidence: dict[int, dict[str, str]] = PrivateAttr(default_factory=dict)

    def history(self) -> dict[str, Any]:
        return {**self.model_dump(exclude={"variant_sources"}), "evidence": self._evidence}

    @model_validator(mode="after")
    def valid(self) -> CreditEdit:
        if (len(self.names) != len(self.international) or len(self.joins) + 1 != len(self.names)
                or (self.variant_sources is not None and len(self.variant_sources) != len(self.names))
                or len(set(self.track_ids)) != len(self.track_ids)
                or any(not name.strip() for name in self.names) or not all(self.joins)
                or any(len(s) > 4096 or any(c in s for c in "\0\r\n") for s in self.names + self.joins + self.international)):
            raise fail(422, "intl.credit_invalid")
        return self

    def layout(self) -> credits.Credit:
        parts = [self.names[0]]
        for join, name in zip(self.joins, self.names[1:], strict=True):
            parts.extend((join, name))
        return credits.manual(parts, [
            alt.strip() if not same_spelling(alt, name) else ""
            for name, alt in zip(self.names, self.international, strict=True)
        ])


def _plural_layout(original: str, plural: list[str], alternate: str) -> credits.Credit | None:
    """A plural supplies boundaries only if every name is present in the same order."""
    if len(plural) < 2:
        return None
    parts = credits.choices(original)
    start, separators = 0, []
    for end in range(1, len(parts), 2):
        if len(separators) < len(plural) - 1 and key("".join(parts[start:end])) == key(plural[len(separators)]):
            separators.append(end)
            start = end + 1
    if len(separators) + 1 != len(plural) or key("".join(parts[start:])) != key(plural[-1]):
        return None
    if not credits.valid_separators(parts, separators):
        return None
    return credits.confirmed_credit(original, separators, alternate)


def _role(join: str) -> str:
    word = join.strip().casefold().rstrip(".")
    if word in ("feat", "ft", "featuring"):
        return "featured"
    return "with" if word == "with" else "co_artist"


def _rows(track: Track, tag: str) -> list[dict[str, Any]]:
    tags = track.current_tags
    values = T.get_values(tags, tag)
    source = T.get_values(track.original_tags, tag)
    plural = T.get_values(tags, tag + "S")
    intl = T.get_values(tags, tag + T.INTL_SUFFIX)
    saved = credits.layouts(tags, tag)
    rows = []
    members = []
    for index, original in enumerate(values):
        if not original.strip():
            continue
        alternate = intl[index] if index < len(intl) and not same_spelling(intl[index], original) else ""
        layout = credits.occurrence(saved, original, index)
        confirmed = layout is not None
        if not layout and len(values) == 1:
            layout = _plural_layout(original, plural, alternate)
        if layout is None:
            layout = credits.Credit(original, [], [alternate])
            origin = "source"
        else:
            origin = "manual" if layout.segments else "layout" if confirmed else "plural"
        parts = layout.parts
        names, joins = parts[::2], parts[1::2]
        members.extend(names)
        rows.append({
            "tag": tag, "track_ids": [track.id], "original": original, "index": index,
            "source_text": source[index] if index < len(source) else "",
            "parts": credits.choices(original), "separators": layout.separators,
            "names": names, "joins": joins, "roles": ["lead", *map(_role, joins)],
            "international": layout.international if layout.matches(alternate) else [""] * len(names),
            "whole_alternate": alternate if not layout.matches(alternate) else "",
            "confirmed": confirmed, "origin": origin, "plural": plural,
        })
    # Never attach multiple external IDs by positional guesswork.
    id_key = f"MUSICBRAINZ_{tag}ID"
    identifiers = T.get_values(tags, id_key)
    if not identifiers and source == values:
        identifiers = T.get_values(track.original_tags, id_key)
    external = tag_formats.canonical(id_key, identifiers[0]) if len(identifiers) == len(members) == 1 else None
    normalized = [key(n) for n in members]
    for row in rows:
        row["plural_conflict"] = bool(plural and normalized != [key(n) for n in plural])
        row["ambiguous"] = bool(row["whole_alternate"]) or any(normalized.count(key(n)) > 1 for n in row["names"])
        row["external_ids"] = ["musicbrainz:" + external] if external else [""] * len(row["names"])
    return rows


def review(album_id: int, tracks: list[Track]) -> list[dict[str, Any]]:
    """Identify occurrences within this album and suggest unambiguous reuse, never silently write it."""
    rows = [r for track in tracks for base in T.INTL_ARTIST_BASES for r in _rows(track, base)]
    ids: dict[str, set[str]] = defaultdict(set)
    variants: dict[str, set[str]] = defaultdict(set)
    ambiguous = set()
    for row in rows:
        for name, external, alt in zip(row["names"], row["external_ids"], row["international"], strict=True):
            if external:
                ids[key(name)].add(external)
            if alt:
                variants[key(name)].add(alt)
            if row["ambiguous"]:
                ambiguous.add(key(name))
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        row["artist_ids"], row["suggested_international"] = [], []
        for i, name in enumerate(row["names"]):
            normalized = key(name)
            conflict = normalized in ambiguous or len(ids[normalized]) > 1 or len(variants[normalized]) > 1
            row["ambiguous"] |= conflict
            identity = [album_id, normalized]
            if conflict:
                identity.extend([row["tag"], row["track_ids"][0], row["index"], i])
            row["artist_ids"].append(hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24])
            suggestion = "" if conflict or row["international"][i] else next(iter(variants[normalized]), "")
            row["suggested_international"].append(suggestion)
        fingerprint = json.dumps({k: v for k, v in row.items() if k != "track_ids"}, ensure_ascii=False)
        if fingerprint in grouped:
            grouped[fingerprint]["track_ids"].extend(row["track_ids"])
        else:
            grouped[fingerprint] = row
    return list(grouped.values())


def _operations(tags: T.Tags, tag: str, edits: dict[int, CreditEdit]) -> list[overlay.TagOp]:
    originals = T.get_values(tags, tag)
    intl_key = tag + T.INTL_SUFFIX
    intl = T.get_values(tags, intl_key)
    if len(intl) > len(originals) or any(
        index >= len(originals) or originals[index] != edit.original for index, edit in edits.items()
    ):
        raise fail(409, "artist_credit.changed")
    layouts = credits.layouts(tags, tag)
    updated = []
    for index, name in enumerate(originals):
        layout = credits.occurrence(layouts, name, index)
        alternate = intl[index] if index < len(intl) else ""
        if index in edits:
            layout = edits[index].layout()
            name, alternate = layout.original, layout.alternate
        updated.append((name, alternate or name, layout))
    names = [name for name, _, _ in updated]
    alternatives = [alt for _, alt, _ in updated]
    serialized, members = [], []
    for index, (name, _, layout) in enumerate(updated):
        if layout:
            if names.count(name) > 1 or layout.occurrence is not None:
                layout = credits.manual(layout.parts, layout.international, index if names.count(name) > 1 else None)
            serialized.append(layout.serialized())
            members.extend(n.strip() for n in layout.parts[::2])
        else:
            members.append(name)
    if all(same_spelling(alt, name) for name, alt in zip(names, alternatives, strict=True)):
        alternatives = []
    result = [
        overlay.TagOp("set", tag, names), overlay.TagOp("set", intl_key, alternatives),
        overlay.TagOp("set", credits.layout_key(tag), serialized),
    ]
    plural = tag + "S"
    if any(edit.replace_plural for edit in edits.values()) or (len(members) > 1 and not T.get_values(tags, plural)):
        result.append(overlay.TagOp("set", plural, members))
    return result


def edit_ops(
    tracks: dict[int, Track], edits: list[CreditEdit], occupied: set[tuple[int, str]],
) -> dict[int, list[overlay.TagOp]]:
    grouped: dict[tuple[int, str], dict[int, CreditEdit]] = defaultdict(dict)
    for edit in edits:
        for tid in edit.track_ids:
            pair = tid, edit.tag
            if tid not in tracks or pair in occupied or edit.index in grouped[pair]:
                raise fail(409, "artist_credit.changed")
            grouped[pair][edit.index] = edit
    ops: dict[int, list[overlay.TagOp]] = defaultdict(list)
    for (tid, tag), items in grouped.items():
        ops[tid].extend(_operations(tracks[tid].current_tags, tag, items))
    return ops


def edition_ops(tags: T.Tags, tag: str, value: str) -> list[overlay.TagOp] | None:
    """Keep confirmed credit boundaries. A catalogue string cannot resolve conflicting local lists."""
    original = T.get_first(tags, tag) or ""
    alternate = T.get_first(tags, tag + T.INTL_SUFFIX) or ""
    plural = T.get_values(tags, tag + "S")
    layout = credits.occurrence(credits.layouts(tags, tag), original, 0)
    if not layout:
        layout = _plural_layout(original, plural, alternate)
    members = layout.parts[::2] if layout else [original]
    if plural and list(map(key, plural)) != list(map(key, members)):
        return None
    if alternate and key(original) != key(value):
        return None
    result = [overlay.TagOp("set", T.find_key(tags, tag) or tag, [value])]
    if not layout and not plural:
        return result
    parts = [value]
    if len(members) > 1:
        # Split only on the already confirmed joins, including custom ones.
        tail = value
        parts = []
        for join in layout.parts[1::2]:
            name, found, tail = tail.partition(join)
            if not found or not name.strip():
                return None
            parts.extend([name, join])
        if not tail.strip():
            return None
        parts.append(tail)
        if any(not (same_spelling(a, b) or editorial_variant(a, b))
               for a, b in zip(members, parts[::2], strict=True)):
            return None
    if layout:
        updated = credits.manual(parts, layout.international)
        result.append(overlay.TagOp("set", credits.layout_key(tag), [updated.serialized()]))
    if plural:
        result.append(overlay.TagOp("set", tag + "S", parts[::2]))
    return result
