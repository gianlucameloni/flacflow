"""Split only explicitly selected fields on a literal separator."""

from typing import Literal

from pydantic import BaseModel

from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param

SEPARATORS = {"semicolon": ";", "comma": ",", "pipe": "|", "slash": "/"}


class Params(BaseModel):
    tags: list[str] = param(["GENRE"], "list[string]", "Tag", "Usa una regola per ogni separatore.")
    separator: Literal["semicolon", "comma", "pipe", "slash"] = param(
        "semicolon", "enum", "Separatore",
        "Controlla i nomi con virgole e i generi come Pop/Rock nell’anteprima.",
        [("semicolon", "Punto e virgola (;)"), ("comma", "Virgola (,)"), ("pipe", "Barra verticale (|)"), ("slash", "Barra (/)")],
    )


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    selected = {name.strip().upper() for name in params.tags}
    separator = SEPARATORS[params.separator]
    for track in tracks:
        for key, values in track.tags.items():
            if key.upper() not in selected or T.is_intl_key(key) or T.is_original_key(key):
                continue
            if not any(separator in value for value in values):
                continue
            parts = [piece.strip() for value in values for piece in value.split(separator) if piece.strip()]
            if parts:
                track.tags[key] = list(dict.fromkeys(parts))
    return RuleResult(tracks)


RULE = RuleType(
    "split_values", "Separa i valori dei tag",
    "Scrive più valori nello stesso tag e rimuove i duplicati identici. Mantiene l’ordine.",
    Params, run,
)
