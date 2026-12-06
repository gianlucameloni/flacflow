"""tag_set: set a tag from a template (DESIGN 6.1), rendered per track without sanitizing."""

from __future__ import annotations

from pydantic import BaseModel, field_validator

from .. import tags as T
from ..overlay import OverlayError, validate_key
from ..template import TemplateError, parse, render_text
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, clone_tracks, param


class Params(BaseModel):
    tag: str = param("ALBUMARTIST", "string", "Tag")
    value: str = param("{artist}", "template", "Valore", "Template: {artist}, {track:02}, {a|b}, {cond?testo}…")
    mode: str = param(
        "only_if_empty",
        "enum",
        "Modalità",
        "",
        [("only_if_empty", "Solo se vuoto"), ("overwrite", "Sovrascrivi")],
    )

    @field_validator("tag")
    @classmethod
    def _tag(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("indicare un tag")
        return v.strip()

    @field_validator("value")
    @classmethod
    def _value(cls, v: str) -> str:
        try:
            parse(v)
        except TemplateError as exc:
            raise ValueError(str(exc)) from exc
        return v

    @field_validator("mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in ("only_if_empty", "overwrite"):
            raise ValueError("modalità non valida")
        return v


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    multidisc = ctx.multidisc()
    try:
        validate_key(params.tag)
    except OverlayError as exc:
        return RuleResult(
            tracks, [RuleWarning(None, "tag_set", f"Nome tag non valido, regola saltata: {exc}", "error")]
        )
    for t in tracks:
        if params.mode == "only_if_empty" and any(
            v.strip() for v in T.get_values(t.tags, params.tag)
        ):
            continue
        rendered = render_text(params.value, ctx.template_ctx(t, multidisc)).text.strip()
        if not rendered:
            warnings.append(
                RuleWarning(t.id, "tag_set", f"{params.tag}: il template produce un valore vuoto", "info")
            )
            continue
        t.tags = T.set_values(t.tags, params.tag, [rendered])
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "tag_set",
    "Imposta tag",
    "Imposta un tag con un valore (template) per ogni traccia.",
    Params,
    run,
)
