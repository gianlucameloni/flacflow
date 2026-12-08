"""split_feat: detect guest artists in ARTIST («A feat. B», «A (ft. B)», «A [featuring B]»).

Modes: ``to_title`` (ARTIST keeps the main artist, TITLE gets « (feat. B)»), ``to_artists`` (ARTIST keeps
the main artist, the multi-valued ARTISTS tag becomes [main, B…]), ``warn`` (warning only).
Markers must be whole words (so «Defeater», «Soft.Cell» never match), are case-insensitive and
Unicode-aware; names keep their original casing. Multi-valued ARTIST is handled value by value.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from pydantic import BaseModel, field_validator

from ...i18n import LocalizedValueError, Msg
from .. import tags as T
from .base import AlbumContext, RuleResult, RuleType, RuleWarning, clone_tracks, param

DEFAULT_MARKERS = ["feat.", "ft.", "featuring", "feat"]
_OPEN = r"[(\[（［]"
_CLOSE = r"[)\]）］]"
_GUEST_SPLIT = re.compile(r"\s*[,、]\s*|\s*&\s*|\s+and\s+|\s+e\s+", re.IGNORECASE)


class Params(BaseModel):
    mode: str = param(
        "to_title",
        "enum",
        "Modalità",
        "",
        [
            ("to_title", "Sposta nel titolo: «(feat. X)»"),
            ("to_artists", "Sposta in ARTISTS (multi-valore)"),
            ("warn", "Solo avviso"),
        ],
    )
    markers: list[str] = param(
        list(DEFAULT_MARKERS),
        "list[string]",
        "Marcatori",
        "Parole intere, senza distinguere maiuscole. Si possono aggiungere with, &, x, vs. "
        "(attenzione: «&» e «x» possono far parte di un nome d'artista).",
    )
    include_albumartist: bool = param(
        False,
        "bool",
        "Agisci anche su ALBUMARTIST",
        "Toglie gli ospiti da ALBUMARTIST (con «Sposta in ARTISTS» li mette in ALBUMARTISTS; "
        "con «Sposta nel titolo» li segnala soltanto).",
    )
    title_label: str = param("feat.", "string", "Etichetta nel titolo", "Testo usato in «(feat. X)».")

    @field_validator("mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in ("to_title", "to_artists", "warn"):
            raise LocalizedValueError(Msg("rule.mode_invalid"))
        return v

    @field_validator("markers")
    @classmethod
    def _markers(cls, v: list[str]) -> list[str]:
        out = [m.strip() for m in v if m.strip()]
        if not out:
            raise LocalizedValueError(Msg("rule.marker_required"))
        return out


def _marker_alt(markers: list[str]) -> str:
    return "|".join(re.escape(m) for m in sorted(set(markers), key=len, reverse=True))


def _compile(markers: list[str]) -> tuple[re.Pattern[str], re.Pattern[str]]:
    alt = _marker_alt(markers)
    # after a marker: whitespace, or nothing when the marker itself ends with a dot ("feat.B")
    sep = r"(?:\s+|(?<=\.)\s*)"
    bracket = re.compile(
        rf"\s*{_OPEN}\s*(?<!\w)(?:{alt}){sep}(?P<g>[^)\]）］]+?)\s*{_CLOSE}", re.IGNORECASE
    )
    bare = re.compile(rf"(?<![\w(\[（［])(?:{alt}){sep}(?P<g>\S.*)$", re.IGNORECASE)
    return bracket, bare


@dataclass
class Split:
    main: str
    guests: str  # as written, e.g. "B & C"

    def names(self) -> list[str]:
        return [g.strip() for g in _GUEST_SPLIT.split(self.guests) if g.strip()]


def split_value(value: str, pats: tuple[re.Pattern[str], re.Pattern[str]]) -> Split | None:
    bracket, bare = pats
    m = bracket.search(value)
    if m is not None:
        main = re.sub(r"\s+", " ", f"{value[: m.start()]} {value[m.end():]}").strip(" ,;、")
        guests = m.group("g").strip()
    else:
        m = bare.search(value)
        if m is None:
            return None
        main = value[: m.start()].strip(" ,;、")
        guests = m.group("g").strip()
    if not main or not guests:
        return None
    return Split(main, guests)


def _canon(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip().casefold()


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        k = _canon(v)
        if k not in seen:
            seen.add(k)
            out.append(v)
    return out


def _title_has_feat(title: str, guests: list[str], pats: tuple[re.Pattern[str], re.Pattern[str]]) -> bool | None:
    """True: the title already lists these guests; False: it has a bracketed feat for others;
    None: nothing to go on (a bare «feat» inside a title is not trusted to mean a credit)."""
    bracket, bare = pats
    wanted = {_canon(g) for g in guests}
    m = bracket.search(title)
    if m is not None:
        present = {_canon(n) for n in Split("", m.group("g")).names()}
        return wanted <= present
    m = bare.search(title)
    if m is not None and wanted <= {_canon(n) for n in Split("", m.group("g")).names()}:
        return True
    return None


def _extract(values: list[str], pats: tuple[re.Pattern[str], re.Pattern[str]]) -> tuple[list[str], list[str], list[str]] | None:
    """(new values, guest strings as written, individual guest names) or None if nothing matched."""
    mains: list[str] = []
    written: list[str] = []
    names: list[str] = []
    hit = False
    for v in values:
        sp = split_value(v, pats)
        if sp is None:
            mains.append(v)
            continue
        hit = True
        mains.append(sp.main)
        written.append(sp.guests)
        names.extend(sp.names())
    if not hit:
        return None
    return _dedupe(mains), written, _dedupe(names)


def run(ctx: AlbumContext, params: Params) -> RuleResult:
    tracks = clone_tracks(ctx)
    warnings: list[RuleWarning] = []
    pats = _compile(params.markers)
    for t in tracks:
        art = [v for v in T.get_values(t.tags, "ARTIST") if v.strip()]
        found = _extract(art, pats) if art else None
        aa = [v for v in T.get_values(t.tags, "ALBUMARTIST") if v.strip()] if params.include_albumartist else []
        found_aa = _extract(aa, pats) if aa else None
        if found is None and found_aa is None:
            continue
        if params.mode == "warn":
            for label, f in (("ARTIST", found), ("ALBUMARTIST", found_aa)):
                if f is not None:
                    warnings.append(
                        RuleWarning(t.id, "split_feat", Msg("rule.feat_to_split", label=label, guests=", ".join(f[1])), "warning")
                    )
            continue
        new_tags = t.tags
        if found is not None:
            mains, written, names = found
            if params.mode == "to_artists":
                new_tags = T.set_values(new_tags, "ARTIST", mains)
                new_tags = T.set_values(new_tags, "ARTISTS", _dedupe([*mains, *names]))
            else:
                titles = [v for v in T.get_values(t.tags, "TITLE") if v.strip()]
                if not titles:
                    warnings.append(
                        RuleWarning(t.id, "split_feat", Msg("rule.feat_no_title", guests=", ".join(written)), "warning")
                    )
                    continue
                title = titles[0]
                state = _title_has_feat(title, names, pats)
                if state is False:
                    warnings.append(
                        RuleWarning(t.id, "split_feat", Msg("rule.feat_title_has"), "warning")
                    )
                    continue
                new_tags = T.set_values(new_tags, "ARTIST", mains)
                if state is None:
                    guests = ", ".join(written)
                    new_tags = T.set_values(
                        new_tags, "TITLE", [f"{title} ({params.title_label} {guests})", *titles[1:]]
                    )
        if found_aa is not None:
            mains_aa, written_aa, names_aa = found_aa
            if params.mode == "to_artists":
                new_tags = T.set_values(new_tags, "ALBUMARTIST", mains_aa)
                new_tags = T.set_values(new_tags, "ALBUMARTISTS", _dedupe([*mains_aa, *names_aa]))
            else:
                warnings.append(
                    RuleWarning(t.id, "split_feat", Msg("rule.feat_aa_not_moved", guests=", ".join(written_aa)), "info")
                )
        t.tags = new_tags
    return RuleResult(tracks, warnings)


RULE = RuleType(
    "split_feat",
    "Separa artisti ospiti (feat.)",
    "Riconosce gli ospiti in ARTIST («A feat. B», «A (ft. B)») e li sposta nel titolo come "
    "«(feat. B)», in un tag ARTISTS multi-valore, oppure li segnala soltanto.",
    Params,
    run,
)
