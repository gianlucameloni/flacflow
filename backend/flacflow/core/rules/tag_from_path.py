"""tag_from_path: fill tags from named regex groups applied to the file name/folder/path."""

from __future__ import annotations

import re

from pydantic import BaseModel, field_validator

from ...i18n import LocalizedValueError, Msg, error_msg
from .. import tags as T
from ..overlay import OverlayError, validate_key
from .base import (
    AlbumContext,
    RuleResult,
    RuleType,
    RuleWarning,
    TrackState,
    check_regex,
    clone_tracks,
    param,
)

ALIASES = {
    "disc": "DISCNUMBER",
    "track": "TRACKNUMBER",
    "title": "TITLE",
    "artist": "ARTIST",
    "album": "ALBUM",
    "albumartist": "ALBUMARTIST",
    "year": "DATE",
}
NUMERIC_TAGS = {"DISCNUMBER", "TRACKNUMBER", "DISCTOTAL", "TRACKTOTAL"}


class Params(BaseModel):
    pattern: str = param(
        r"^(?P<track>\d+) - (?P<title>.+)$",
        "regex",
        "Espressione regolare",
        "Gruppi nominati: disc, track, title, artist, album, albumartist, year; "
        "altri nomi diventano tag in maiuscolo.",
    )
    source: str = param(
        "filename",
        "enum",
        "Applica a",
        "Nome file senza estensione, nome della cartella o percorso relativo.",
        [("filename", "Nome file"), ("folder", "Nome cartella"), ("path", "Percorso relativo")],
    )
    mode: str = param(
        "only_if_empty",
        "enum",
        "Modalità",
        "",
        [("only_if_empty", "Solo se vuoto"), ("overwrite", "Sovrascrivi")],
    )

    @field_validator("pattern")
    @classmethod
    def _re(cls, v: str) -> str:
        return check_regex(v)

    @field_validator("source")
    @classmethod
    def _source(cls, v: str) -> str:
        if v not in ("filename", "folder", "path"):
            raise LocalizedValueError(Msg("rule.source_invalid"))
        return v

    @field_validator("mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in ("only_if_empty", "overwrite"):
            raise LocalizedValueError(Msg("rule.mode_invalid"))
        return v


def source_text(track: TrackState, source: str) -> str:
    if source == "folder":
        return track.folder_name
    if source == "path":
        return track.rel_path
    return track.stem


def match_track(params: Params, track: TrackState) -> dict[str, str] | None:
    """Named groups (non-None) if the pattern matches the configured source, else None."""
    m = re.search(params.pattern, source_text(track, params.source))
    if m is None:
        return None
    return {k: v for k, v in m.groupdict().items() if v is not None}


def tag_name(group: str) -> str:
    return ALIASES.get(group.casefold(), group.upper())


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    for t in tracks:
        groups = match_track(params, t)
        if groups is None:
            warnings.append(
                RuleWarning(t.id, "tag_from_path", Msg("rule.path_no_match"), "info")
            )
            continue
        for g, value in groups.items():
            name = tag_name(g)
            try:
                validate_key(name)
            except OverlayError as exc:
                warnings.append(
                    RuleWarning(t.id, "tag_from_path", Msg("rule.path_group_ignored", group=g, error=error_msg(exc)), "error")
                )
                continue
            value = value.strip()
            if name in NUMERIC_TAGS and value.isdigit():
                value = str(int(value))
            if not value:
                continue
            existing = [v for v in T.get_values(t.tags, name) if v.strip()]
            if existing and params.mode == "only_if_empty":
                continue
            t.tags = T.set_values(t.tags, name, [value])
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "tag_from_path",
    "Tag da percorso",
    "Ricava i tag da nome file o cartella con una regex a gruppi nominati.",
    Params,
    run,
)
