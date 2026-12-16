"""Opt-in GENRE cleanup. The rule only consults the user's literal aliases."""

from __future__ import annotations

from pydantic import BaseModel, field_validator

from ...i18n import LocalizedValueError, Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param


def _clean(value: str) -> str:
    return " ".join(value.split())


def _aliases(rows: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for row in rows:
        if not row.strip():
            continue
        source, _, target = row.partition("=")
        key = _clean(source).casefold()
        value = _clean(target)
        if not key or not value or "=" in value or ";" in row or result.get(key, value) != value:
            raise LocalizedValueError(Msg("rule.genre_alias_invalid"))
        result[key] = value
    # Each destination must be stable when the pipeline runs a second time.
    if any(result.get(v.casefold(), v) != v for v in result.values()):
        raise LocalizedValueError(Msg("rule.genre_alias_invalid"))
    return result


class Params(BaseModel):
    aliases: list[str] = param(
        [], "list[string]", "Alias",
        "Una coppia per riga, ad esempio Hip Hop = Hip-Hop. Il confronto ignora le maiuscole.",
    )
    split_semicolons: bool = param(
        False, "bool", "Separa al punto e virgola",
        "Scrive valori distinti per Jazz; Soul. Mantiene Pop/Rock e i nomi con virgole.",
    )

    @field_validator("aliases")
    @classmethod
    def validate_aliases(cls, rows: list[str]) -> list[str]:
        _aliases(rows)
        return rows


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    aliases = _aliases(params.aliases)
    for track in tracks:
        key = T.find_key(track.tags, "GENRE")
        if key is None:
            continue
        genres: dict[str, str] = {}
        for raw in track.tags[key]:
            for part in raw.split(";") if params.split_semicolons else [raw]:
                if value := _clean(part):
                    value = aliases.get(value.casefold(), value)
                    genres.setdefault(value.casefold(), value)
        track.tags = T.set_values(track.tags, key, list(genres.values()))
    return RuleResult(tracks)


RULE = RuleType(
    "canonicalize_genres",
    "Uniforma i generi",
    "Ripulisce gli spazi in GENRE, applica gli alias scelti e rimuove i duplicati mantenendo il primo valore.",
    Params,
    run,
)
