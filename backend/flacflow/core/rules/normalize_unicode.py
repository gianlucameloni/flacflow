"""normalize_unicode: NFC on tag values, optional fullwidth-to-ASCII, whitespace cleanup.

NFC is always applied. The optional "NFKC" step is deliberately NOT ``unicodedata.normalize("NFKC")``
(that would turn ㈱ into (株), ½ into 1⁄2, superscripts into digits...): it only maps the fullwidth
Latin letters, digits and ASCII punctuation (U+FF01..U+FF5E) to ASCII and the ideographic space
(U+3000) to a plain space. CJK, halfwidth katakana and every other compatibility form are untouched.
"""

from __future__ import annotations

import re
import unicodedata

from pydantic import BaseModel

from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param

_FULLWIDTH = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
_FULLWIDTH[0x3000] = 0x20
_HSPACE = re.compile(r"[^\S\r\n]+")


class Params(BaseModel):
    tags: list[str] = param(
        [], "list[string]", "Tag", "Tag su cui agire; vuoto = tutti i tag."
    )
    fullwidth: bool = param(
        False,
        "bool",
        "Larghezza piena → ASCII",
        "Converte lettere latine, cifre e punteggiatura a larghezza piena (Ａ１！) in ASCII. "
        "Non tocca CJK né altre forme di compatibilità (㈱, ½, apici).",
    )
    spaces: bool = param(
        True, "bool", "Pulisci gli spazi", "Riduce gli spazi ripetuti a uno e toglie quelli a inizio e fine."
    )
    keys: bool = param(False, "bool", "Normalizza anche i nomi dei tag", "NFC sui nomi dei tag.")


def fullwidth_to_ascii(value: str) -> str:
    return value.translate(_FULLWIDTH)


def normalize_value(value: str, params: Params) -> str:
    v = unicodedata.normalize("NFC", value)
    if params.fullwidth:
        v = fullwidth_to_ascii(v)
    if params.spaces:
        v = _HSPACE.sub(" ", v).strip()
    return v


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    targets = {t.casefold() for t in params.tags}
    for t in tracks:
        out: T.Tags = {}
        for key, values in t.tags.items():
            new_key = unicodedata.normalize("NFC", key) if params.keys else key
            if (not targets and not T.is_intl_key(key)) or key.casefold() in targets or new_key.casefold() in targets:
                values = [normalize_value(v, params) for v in values]
            bucket = out.setdefault(new_key, [])
            bucket.extend(values)
        t.tags = out
    return RuleResult(tracks)


RULE = RuleType(
    "normalize_unicode",
    "Normalizza Unicode",
    "Forma NFC (accenti composti, come richiesto da macOS/SMB), larghezza piena → ASCII "
    "opzionale e pulizia degli spazi doppi o a inizio e fine valore.",
    Params,
    run,
)
