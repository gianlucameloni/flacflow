"""Shared types for rules: album context, track state, warnings, rule-type descriptors.

Rules are pure: ``run(ctx, params) -> RuleResult`` never performs I/O and never mutates ``ctx``.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from ...i18n import LocalizedValueError, Msg
from .. import tags as T
from ..template import TemplateContext, album_is_multidisc

Severity = Literal["info", "warning", "error"]


@dataclass
class TrackState:
    id: int
    filename: str  # with extension
    rel_path: str  # relative to the source root
    folder_name: str  # name of the folder directly containing the file
    disc_folder: str | None
    suggested_disc: int | None
    tags: T.Tags
    pictures: list[dict[str, Any]]
    sample_rate: int = 0
    bit_depth: int = 0

    @property
    def stem(self) -> str:
        return self.filename.rsplit(".", 1)[0] if "." in self.filename else self.filename

    def clone(self) -> TrackState:
        return TrackState(
            self.id,
            self.filename,
            self.rel_path,
            self.folder_name,
            self.disc_folder,
            self.suggested_disc,
            {key: values.copy() for key, values in self.tags.items()},
            copy.deepcopy(self.pictures),
            self.sample_rate,
            self.bit_depth,
        )


@dataclass
class AlbumContext:
    album_id: int
    folder_rel: str
    folder_name: str
    provider_name: str | None
    tracks: list[TrackState]
    zip_name: str | None = None  # name of the ZIP the album was opened from (DESIGN 14.10)

    def multidisc(self) -> bool:
        return album_is_multidisc([(t.tags, t.suggested_disc) for t in self.tracks])

    def template_ctx(self, track: TrackState, multidisc: bool | None = None) -> TemplateContext:
        return TemplateContext(
            tags=track.tags,
            multidisc=self.multidisc() if multidisc is None else multidisc,
            ext=track.filename.rsplit(".", 1)[-1] if "." in track.filename else "",
            provider=self.provider_name or "",
            samplerate=track.sample_rate or None,
            bitdepth=track.bit_depth or None,
            suggested_disc=track.suggested_disc,
        )


@dataclass
class RuleWarning:
    track_id: int | None
    rule: str
    message: Any
    severity: Severity = "warning"
    data: dict[str, Any] | None = None  # machine-readable extras, e.g. a suggested one-click fix

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "track_id": self.track_id,
            "rule": self.rule,
            "message": self.message,
            "severity": self.severity,
        }
        if self.data is not None:
            out["data"] = self.data
        return out


@dataclass
class RuleResult:
    tracks: list[TrackState]
    warnings: list[RuleWarning] = field(default_factory=list)


def clone_tracks(ctx: AlbumContext) -> list[TrackState]:
    return [t.clone() for t in ctx.tracks]


# ------------------------------------------------------------------ parameter schema


def param(
    default: Any,
    kind: str,
    label: str,
    help: str = "",  # noqa: A002
    options: list[tuple[str, str]] | None = None,
) -> Any:
    """Pydantic field carrying UI metadata. kinds: string, bool, enum, list[string], regex, template."""
    extra: dict[str, Any] = {"kind": kind, "label": label, "help": help}
    if options:
        extra["options"] = [{"value": v, "label": lab} for v, lab in options]
    if isinstance(default, list):
        return Field(default_factory=lambda d=default: list(d), json_schema_extra=extra)
    return Field(default, json_schema_extra=extra)


def check_regex(value: str) -> str:
    try:
        re.compile(value)
    except re.error as exc:
        raise LocalizedValueError(Msg("rule.regex_invalid", error=str(exc))) from exc
    return value


@dataclass
class RuleType:
    type: str
    label: str
    description: str
    params_model: type[BaseModel]
    run: Callable[[AlbumContext, Any], RuleResult]
    is_check: bool = False  # check_* rules only emit warnings

    def schema(self) -> dict[str, Any]:
        fields = []
        for name, f in self.params_model.model_fields.items():
            extra = f.json_schema_extra if isinstance(f.json_schema_extra, dict) else {}
            if extra.get("hidden"):  # set elsewhere (a global setting injected at run time)
                continue
            default = f.get_default(call_default_factory=True)
            fields.append(
                {
                    "name": name,
                    "kind": extra.get("kind", "string"),
                    "label": extra.get("label", name),
                    "help": extra.get("help", ""),
                    "default": default,
                    "options": extra.get("options"),
                }
            )
        return {
            "type": self.type,
            "label": self.label,
            "description": self.description,
            "is_check": self.is_check,
            "fields": fields,
        }
