"""sort_tags: fill ARTISTSORT / ALBUMARTISTSORT (and optionally COMPOSERSORT) when missing.

A leading article moves to the end: «The Beatles» -> «Beatles, The», «Il Volo» -> «Volo, Il». An elided
article (one ending with an apostrophe) is glued to the word: «L'Amour» -> «Amour, L'». The match is
case-insensitive, the original spelling is kept. A word article needs a space after it, and a name
that would be left empty is not touched. Multi-value tags are handled value by value.

Existing sort tags are never overwritten. A sort tag is written only when at least one value of the
source tag actually changes (a name without an article would just repeat the source tag).
"""

from __future__ import annotations

import re

from pydantic import BaseModel, field_validator

from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, clone_tracks, param

# "I" is left out on purpose: it would turn «I Am Kloot» into «Am Kloot, I». Add it from the rule.
DEFAULT_ARTICLES = ["The", "A", "An", "Il", "Lo", "La", "Gli", "Le", "L'"]
_APOSTROPHES = "'’ʼ"


class Params(BaseModel):
    articles: list[str] = param(
        list(DEFAULT_ARTICLES),
        "list[string]",
        "Articoli",
        "Articoli iniziali da spostare in fondo, senza distinguere maiuscole. Quelli che finiscono con "
        "un apostrofo (L') si attaccano alla parola. Aggiungi «I» se hai nomi italiani con «I».",
    )
    composer: bool = param(False, "bool", "Anche COMPOSERSORT", "Compila anche COMPOSERSORT da COMPOSER.")

    @field_validator("articles")
    @classmethod
    def _articles(cls, v: list[str]) -> list[str]:
        return [a.strip() for a in v if a.strip()]


def _compile(articles: list[str]) -> re.Pattern[str] | None:
    if not articles:
        return None
    alts = []
    for a in sorted(set(articles), key=len, reverse=True):
        if a[-1] in _APOSTROPHES:
            alts.append(re.escape(a[:-1]) + f"[{_APOSTROPHES}]")  # glued: no space needed
        else:
            alts.append(re.escape(a) + r"(?=\s)")
    return re.compile(r"^(?P<art>" + "|".join(alts) + r")\s*(?P<rest>\S.*)$", re.IGNORECASE)


def sort_name(value: str, pat: re.Pattern[str] | None) -> str:
    """``The Beatles`` -> ``Beatles, The``; the value itself when there is no article to move."""
    if pat is None:
        return value
    m = pat.match(value.strip())
    if m is None:
        return value
    return f"{m.group('rest').strip()}, {m.group('art')}"


def sort_values(values: list[str], pat: re.Pattern[str] | None) -> list[str] | None:
    vals = [v for v in values if v.strip()]
    out = [sort_name(v, pat) for v in vals]
    return out if out != vals else None  # None: nothing would change


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    pat = _compile(params.articles)
    pairs = [("ARTIST", "ARTISTSORT"), ("ALBUMARTIST", "ALBUMARTISTSORT")]
    if params.composer:
        pairs.append(("COMPOSER", "COMPOSERSORT"))
    for t in tracks:
        for src, dst in pairs:
            if any(v.strip() for v in T.get_values(t.tags, dst)):
                continue
            new = sort_values(T.get_values(t.tags, src), pat)
            if new is not None:
                t.tags = T.set_values(t.tags, dst, new)
    return RuleResult(tracks)


RULE = RuleType(
    "sort_tags",
    "Tag di ordinamento",
    "Compila ARTISTSORT e ALBUMARTISTSORT se mancanti spostando l'articolo in fondo («Beatles, The»).",
    Params,
    run,
)
