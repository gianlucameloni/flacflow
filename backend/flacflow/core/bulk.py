"""Bulk tag operations from the tag grid (column menu + tools menu).

Each action computes the new tags of the affected tracks (a pure planning step, also used for the
live preview), and ``apply`` records them as ONE changeset. Rule logic is reused, not duplicated:
``tag_case.convert``, ``tag_from_path`` and ``compute_totals`` run on the album context; "set value"
renders the Phase 2 template engine in plain-text (non path) mode.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlmodel import Session, select

from ..db.models import Album, Changeset, Track, Workspace
from ..i18n import LocalizedValueError, Msg
from . import overlay
from . import tags as T
from .paths import logical_rel
from .pipeline_service import album_context, tracks_by_album
from .providers import load_book
from .rules import compute_totals, tag_case, tag_from_path
from .rules.base import AlbumContext
from .rules.pipeline import format_validation_error
from .template import TemplateError, parse, render_text

Action = Literal[
    "set_value", "find_replace", "case", "rename_tag", "renumber", "from_filename", "totals"
]
MAX_PREVIEW_TRACKS = 200


class BulkError(LocalizedValueError):
    pass


# ------------------------------------------------------------------ params


class SetValueParams(BaseModel):
    tag: str
    value: str = ""  # template; empty removes the tag
    mode: Literal["overwrite", "only_if_empty"] = "overwrite"

    @field_validator("tag")
    @classmethod
    def _tag(cls, v: str) -> str:
        return overlay.validate_key(v.strip())

    @field_validator("value")
    @classmethod
    def _value(cls, v: str) -> str:
        try:
            parse(v)
        except TemplateError as exc:
            raise ValueError(str(exc)) from exc
        return v


class FindReplaceParams(BaseModel):
    tag: str = "*"  # "*" = every tag
    find: str = Field(min_length=1)
    replace: str = ""
    regex: bool = False
    case_sensitive: bool = False


class CaseParams(BaseModel):
    tags: list[str] = Field(min_length=1)
    mode: Literal["title", "lower", "upper", "sentence"] = "title"
    exceptions: list[str] = Field(default_factory=lambda: list(tag_case.SMALL_WORDS))


class RenameParams(BaseModel):
    key: str
    new_key: str

    @field_validator("new_key")
    @classmethod
    def _new(cls, v: str) -> str:
        return overlay.validate_key(v.strip())


class RenumberParams(BaseModel):
    start: int = Field(1, ge=0, le=9999)
    pad: int = Field(0, ge=0, le=4)  # zero-pad width, 0 = none
    set_total: bool = False  # also write TRACKTOTAL (per disc)
    per_disc: bool = True


class FromFilenameParams(tag_from_path.Params):
    pass


class TotalsParams(BaseModel):
    overwrite: bool = False  # recompute even when TRACKTOTAL/DISCTOTAL already exist


PARAMS: dict[str, type[BaseModel]] = {
    "set_value": SetValueParams,
    "find_replace": FindReplaceParams,
    "case": CaseParams,
    "rename_tag": RenameParams,
    "renumber": RenumberParams,
    "from_filename": FromFilenameParams,
    "totals": TotalsParams,
}

LABELS = {a: f"label.bulk_{a}" for a in (
    "set_value", "find_replace", "case", "rename_tag", "renumber", "from_filename", "totals",
)}


# ------------------------------------------------------------------ planning


@dataclass
class Plan:
    action: str
    label: Any
    before: dict[int, T.Tags]
    after: dict[int, T.Tags]  # only tracks whose tags actually change
    names: dict[int, str]
    warnings: list[str] = field(default_factory=list)
    matches: int = 0  # find/replace: number of replaced occurrences
    provider_rule: dict[str, Any] | None = None

    def preview(self) -> dict[str, Any]:
        items = []
        values = 0
        for tid, new in self.after.items():
            diff = tag_diff(self.before[tid], new)
            values += len(diff)
            if len(items) < MAX_PREVIEW_TRACKS:
                items.append({"track_id": tid, "name": self.names.get(tid, ""), "changes": diff})
        return {
            "changed_tracks": len(self.after),
            "changed_values": values,
            "matches": self.matches,
            "items": items,
            "warnings": self.warnings[:50],
            **({"provider_rule": self.provider_rule} if self.provider_rule and self.after else {}),
        }


def tag_diff(old: T.Tags, new: T.Tags) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    old_f = {k.casefold(): (k, v) for k, v in old.items()}
    new_f = {k.casefold(): (k, v) for k, v in new.items()}
    for f, (k, v) in new_f.items():
        o = old_f.get(f)
        if o is None or o[0] != k or list(o[1]) != list(v):
            out.append({"key": k, "old": list(o[1]) if o else [], "new": list(v)})
    for f, (k, v) in old_f.items():
        if f not in new_f:
            out.append({"key": k, "old": list(v), "new": []})
    return out


def _name(t: Track) -> str:
    title = T.get_first(t.current_tags, "TITLE")
    fname = logical_rel(t.rel_path).rsplit("/", 1)[-1]
    return f"{fname} — {title}" if title else fname


def _parse_params(action: str, raw: dict[str, Any]) -> Any:
    model = PARAMS.get(action)
    if model is None:
        raise BulkError(Msg("bulk.unknown_action", action=action))
    try:
        return model(**raw)
    except ValidationError as exc:
        raise BulkError(format_validation_error(exc)) from exc


def _album_contexts(
    session: Session, ws: Workspace, tracks: list[Track]
) -> dict[int, AlbumContext]:
    book = load_book(session)
    albums = {a.id: a for a in session.exec(select(Album).where(Album.workspace_id == ws.id))}
    by_album = tracks_by_album(session, ws, sorted({t.album_id for t in tracks}))
    return {
        aid: album_context(albums[aid], ts, book) for aid, ts in by_album.items()
    }


def _disc_of(t: Track) -> int:
    d = T.leading_int(T.get_first(t.current_tags, "DISCNUMBER"))
    if d is None:
        d = t.suggested_disc
    return d if d is not None else 1


def make_plan(
    session: Session, ws: Workspace, action: str, track_ids: list[int], raw_params: dict[str, Any]
) -> Plan:
    params = _parse_params(action, raw_params)
    tracks = overlay.load_tracks(session, ws, track_ids)
    if not tracks:
        raise BulkError(Msg("bulk.no_tracks"))
    new_tags: dict[int, T.Tags] = {}
    warnings: list[str] = []
    matches = 0
    provider_rule = None

    if action == "set_value":
        ctxs = _album_contexts(session, ws, tracks)
        for t in tracks:
            if params.mode == "only_if_empty" and any(
                v.strip() for v in T.get_values(t.current_tags, params.tag)
            ):
                continue
            if params.value == "":
                new_tags[t.id] = T.remove_key(t.current_tags, params.tag)  # type: ignore[index]
                continue
            ctx = ctxs[t.album_id]
            state = next(s for s in ctx.tracks if s.id == t.id)
            rendered = render_text(params.value, ctx.template_ctx(state)).text.strip()
            if not rendered:
                warnings.append(Msg("bulk.empty_template", name=_name(t)))
                continue
            new_tags[t.id] = T.set_values(t.current_tags, params.tag, [rendered])  # type: ignore[index]

    elif action == "find_replace":
        flags = 0 if params.case_sensitive else re.IGNORECASE
        pattern = params.find if params.regex else re.escape(params.find)
        try:
            rx = re.compile(pattern, flags)
        except re.error as exc:
            raise BulkError(Msg("bulk.invalid_regex", error=str(exc))) from exc
        # In literal mode only backslashes need escaping in a substitution template.
        # The resulting pattern and replacement also work in the reusable rule.
        repl = (
            re.sub(r"\$(\d+)", r"\\g<\1>", params.replace)
            if params.regex else params.replace.replace("\\", "\\\\")
        )

        if params.tag.strip() not in ("", "*"):
            try:
                key = overlay.validate_key(params.tag)
            except overlay.OverlayError:
                pass
            else:
                provider_rule = {
                    "type": "tag_replace",
                    "params": {
                        "tags": [key],
                        "find": pattern,
                        "replace": repl,
                        "ignore_case": not params.case_sensitive,
                        "drop_empty": True,
                    },
                }

        for t in tracks:
            cur = copy.deepcopy(t.current_tags)
            out = copy.deepcopy(cur)
            keys = list(cur) if params.tag.strip() in ("", "*") else []
            if not keys:
                k = T.find_key(cur, params.tag)
                keys = [k] if k is not None else []
            for k in keys:
                vals = []
                for v in cur[k]:
                    try:
                        nv, n = rx.subn(repl, v)
                    except (re.error, IndexError) as exc:  # bad group reference in replacement
                        raise BulkError(Msg("bulk.invalid_replacement", error=str(exc))) from exc
                    matches += n
                    vals.append(nv)
                out = T.set_values(out, k, [v for v in vals if v != ""])
            new_tags[t.id] = out  # type: ignore[index]

    elif action == "case":
        exc = {e.casefold() for e in params.exceptions}
        for t in tracks:
            out = copy.deepcopy(t.current_tags)
            for tag in params.tags:
                k = T.find_key(out, tag)
                if k is not None:
                    out = T.set_values(out, k, [tag_case.convert(v, params.mode, exc) for v in out[k]])
            new_tags[t.id] = out  # type: ignore[index]

    elif action == "rename_tag":
        for t in tracks:
            new_tags[t.id] = T.rename_key(t.current_tags, params.key, params.new_key)  # type: ignore[index]

    elif action == "renumber":
        # grid order is the order of ``track_ids``; numbering restarts per album (and disc)
        groups: dict[tuple[int, int], list[Track]] = {}
        for t in tracks:
            key = (t.album_id, _disc_of(t) if params.per_disc else 0)
            groups.setdefault(key, []).append(t)
        for members in groups.values():
            total = params.start - 1 + len(members)
            for i, t in enumerate(members):
                num = str(params.start + i).zfill(params.pad or 1)
                out = T.set_values(t.current_tags, "TRACKNUMBER", [num])
                if params.set_total:
                    out = T.set_values(out, "TRACKTOTAL", [str(total).zfill(params.pad or 1)])
                new_tags[t.id] = out  # type: ignore[index]

    elif action in ("from_filename", "totals"):
        ctxs = _album_contexts(session, ws, tracks)
        wanted = {t.id for t in tracks}
        for ctx in ctxs.values():
            if action == "totals" and params.overwrite:
                for s in ctx.tracks:
                    s.tags = T.remove_key(T.remove_key(s.tags, "TRACKTOTAL"), "DISCTOTAL")
            module = tag_from_path if action == "from_filename" else compute_totals
            rule_params = params if action == "from_filename" else compute_totals.Params()
            if action == "totals":
                res = compute_totals.run(ctx, compute_totals.Params(), album_tags=False)
            else:
                res = module.run(ctx, rule_params)  # type: ignore[attr-defined]
            names = {t.id: _name(t) for t in tracks}
            for s in res.tracks:
                if s.id in wanted:
                    new_tags[s.id] = s.tags
            for w in res.warnings:
                if w.track_id in wanted:
                    warnings.append(f"{names[w.track_id]}: {w.message}")  # type: ignore[index]
    else:  # pragma: no cover
        raise BulkError(Msg("bulk.unknown_action", action=action))

    before = {t.id: t.current_tags for t in tracks}  # type: ignore[misc]
    after = {
        tid: tags
        for tid, tags in new_tags.items()
        if not overlay.tags_equal(tags, before[tid])
    }
    label: Msg = Msg(LABELS[action])
    if action in ("set_value", "find_replace") and getattr(params, "tag", "*") not in ("", "*"):
        label = Msg("label.bulk_with_tag", base=label, tag=params.tag)
    elif action == "rename_tag":
        label = Msg("label.bulk_rename", base=label, key=params.key, new_key=params.new_key)
    return Plan(action, label, before, after, {t.id: _name(t) for t in tracks}, warnings, matches, provider_rule)  # type: ignore[misc]


@overlay.locked
def apply_plan(session: Session, ws: Workspace, plan: Plan) -> Changeset | None:
    changes = [
        overlay.TrackChange(
            tid, {"tags": copy.deepcopy(plan.before[tid])}, {"tags": copy.deepcopy(new)}
        )
        for tid, new in plan.after.items()
    ]
    return overlay.record_changeset(session, ws, plan.label, changes, kind="bulk")
