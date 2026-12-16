"""Providers + pipelines in the DB: seeding, loading, suggestion (DESIGN 4.1/4.4)."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ..db.models import Provider, Rule
from ..i18n import LocalizedValueError, Msg, join
from . import tag_schema
from . import tags as T
from .rules import AlbumContext, get_rule_type
from .rules.pipeline import RuleSpec
from .rules.sort_tags import DEFAULT_ARTICLES
from .rules.tag_from_path import Params as FromPathParams
from .rules.tag_from_path import match_track
from .tag_formats import DEFAULT_PRECISION, get_date_precision

COMMON = "common"

TITLE_SUFFIXES = [
    " (192kHz24bit)",
    " (Live1999)",
    " (Album Version (With Interlude))",
    " (Album Version (Explicit))",
    " (Explicit Album Version)",
    " (Clean Album Version)",
    " (Album Version)",
]
REQUIRED_TAGS = tag_schema.DEFAULT_REQUIRED
SORT_COMPILATION_TAGS = tag_schema.SORT_COMPILATION_TAGS
LYRICS_TAGS = tag_schema.LYRICS_TAGS  # lyrics fetched from LRCLIB (DESIGN 18.1) must survive the whitelist
INTL_TAGS = tag_schema.INTL_TAGS  # international titles (DESIGN 18.10) must survive it too

EMPTY_HINTS: dict[str, Any] = {"tags": [], "file_regex": "", "folder_regex": "", "zip_regex": ""}
EMPTY_AUTO: dict[str, Any] = {"enabled": False, "allow_warnings": False, "export_profile_id": None, "cleanup": "keep"}
AUTO_CLEANUPS = ("keep", "archive")  # never "delete" (DESIGN 14.11)
MAX_TAG_HINTS = 20


def normalize_hints(raw: Any) -> dict[str, Any]:
    """Canonical hints from a stored / submitted value. The legacy ``path_regex`` / ``tag_key`` /
    ``tag_regex`` are converted. Raises ``ValueError`` (Italian message) on a bad regex."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise LocalizedValueError(Msg("prov.hints_object"))
    out: dict[str, Any] = {"tags": [], "file_regex": "", "folder_regex": "", "zip_regex": ""}
    tags = raw.get("tags") or []
    if not isinstance(tags, list) or len(tags) > MAX_TAG_HINTS:
        raise LocalizedValueError(Msg("prov.hints_max", max=MAX_TAG_HINTS))
    for t in tags:
        if not isinstance(t, dict):
            raise LocalizedValueError(Msg("prov.hint_row"))
        key, rx = str(t.get("key") or "").strip(), str(t.get("regex") or "")
        if not rx:
            continue  # an empty row is just not filled in
        out["tags"].append({"key": key, "regex": _compiled(rx, Msg("prov.what_tag_regex"))})
    if raw.get("tag_regex") and not out["tags"]:
        out["tags"].append({"key": str(raw.get("tag_key") or "").strip(), "regex": _compiled(str(raw["tag_regex"]), "tag_regex")})
    for k in ("file_regex", "folder_regex", "zip_regex"):
        out[k] = _compiled(str(raw.get(k) or ""), k)
    if raw.get("path_regex") and not out["folder_regex"]:
        out["folder_regex"] = _compiled(str(raw["path_regex"]), "path_regex")
    return out


def _compiled(rx: str, what: Any) -> str:
    if rx:
        try:
            re.compile(rx)
        except re.error as exc:
            raise LocalizedValueError(Msg("prov.regex_bad", what=what, error=str(exc))) from exc
    return rx


def normalize_auto(raw: Any) -> dict[str, Any]:
    """Canonical automatic-mode options (DESIGN 14.11); ``cleanup`` is never ``delete``."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise LocalizedValueError(Msg("prov.auto_object"))
    cleanup = raw.get("cleanup", "keep")
    if cleanup not in AUTO_CLEANUPS:
        raise LocalizedValueError(Msg("prov.auto_cleanup"))
    pid = raw.get("export_profile_id")
    if pid is not None and (isinstance(pid, bool) or not isinstance(pid, int)):
        raise LocalizedValueError(Msg("prov.auto_profile"))
    assisted = raw.get("assisted", False)
    if not isinstance(assisted, bool):
        raise LocalizedValueError(Msg("prov.auto_assisted_bool"))
    return {
        **({"assisted": True} if assisted else {}),
        "enabled": bool(raw.get("enabled", False)),
        "allow_warnings": bool(raw.get("allow_warnings", False)),
        "export_profile_id": pid,
        "cleanup": cleanup,
    }


def auto_of(p: Provider) -> dict[str, Any]:
    try:
        return normalize_auto(p.auto)
    except ValueError:
        return dict(EMPTY_AUTO)


def _from_path(pattern: str) -> dict[str, Any]:
    return {"type": "tag_from_path", "params": {"pattern": pattern, "source": "filename", "mode": "only_if_empty"}}


SEED_PROVIDERS: list[dict[str, Any]] = [
    {
        "name": "OTOTOY",
        "hints": {"tags": [{"key": "", "regex": "ototoy"}], "file_regex": r"^\d+_\d+_"},
        "rules": [_from_path(r"^(?P<disc>\d+)_(?P<track>\d+)_(?P<title>.+)$")]},
    {
        "name": "Bandcamp",
        "hints": {
            "tags": [{"key": "COMMENT", "regex": r"bandcamp\.com"}],
            "zip_regex": r"^.+ - .+\.zip$",
        },
        "rules": [_from_path(r"^.+? - .+? - (?P<track>\d+) (?P<title>.+)$")],
    },
    {"name": "HDtracks", "hints": {"tags": [{"key": "", "regex": "hdtracks"}]}, "rules": [_from_path(r"^(?P<track>\d+) - (?P<title>.+)$")]},
    {"name": "Qobuz", "hints": {"tags": [{"key": "", "regex": "qobuz"}]}, "rules": []},
]
SEED_COMMON: list[dict[str, Any]] = [
    {"type": "normalize_unicode", "params": {"tags": [], "fullwidth": False, "spaces": True, "keys": False}},
    {"type": "normalize_keys", "params": {}},
    {"type": "split_total", "params": {"track": True, "disc": True}},
    {"type": "strip_patterns", "params": {"patterns": TITLE_SUFFIXES, "tags": ["TITLE"]}},
    # DESIGN 17.5: compilation runs before the whitelist (it reads COMPILATION), so the whitelist also
    # keeps the tags these two rules deal with
    {"type": "compilation", "params": {"value": "Various Artists"}},
    {"type": "normalize_date", "params": {"tags": ["DATE", "ORIGINALDATE"], "placeholder_year_only": True}},
    {"type": "tag_whitelist", "params": {"from_schema": True, "tags": tag_schema.whitelist_tags(tag_schema.default_schema())}},
    {"type": "compute_totals", "params": {}},
    {"type": "sort_tags", "params": {"articles": DEFAULT_ARTICLES, "composer": False}},
    {
        "type": "check_consistency",
        "params": {
            "from_schema": True,
            "tags": list(tag_schema.DEFAULT_ALBUM),
            "missing_is_difference": ["ALBUM", "ALBUMARTIST", "DATE"],
        },
    },
    {"type": "check_required", "params": {"from_schema": True, "tags": list(REQUIRED_TAGS), "recommended": list(tag_schema.DEFAULT_RECOMMENDED)}},
]


def seed_providers(engine: Engine) -> bool:
    """Create the initial providers and Common pipeline when none exist. Returns True if seeded."""
    with Session(engine) as s:
        if s.exec(select(Provider)).first() is not None or s.exec(select(Rule)).first() is not None:
            return False
        for pos, p in enumerate(SEED_PROVIDERS):
            prov = Provider(
                name=p["name"], use_common=True, hints={**EMPTY_HINTS, **p.get("hints", {})},
                auto=dict(EMPTY_AUTO), position=pos,
            )
            s.add(prov)
            s.flush()
            for rpos, r in enumerate(p["rules"]):
                s.add(Rule(provider_id=prov.id, pipeline="provider", position=rpos, type=r["type"], params=r["params"]))
        for rpos, r in enumerate(SEED_COMMON):
            s.add(Rule(provider_id=None, pipeline=COMMON, position=rpos, type=r["type"], params=r["params"]))
        s.commit()
        dismiss_rule_suggestion(s)  # a new installation already has them: nothing to suggest
    return True


# ------------------------------------------------------------------ suggestion of new rules (DESIGN 17.5)

SETTING_SUGGEST_SORT_COMPILATION = "suggest_sort_compilation_dismissed"
SUGGESTED_RULES = ("sort_tags", "compilation")  # the order they are inserted in


def dismiss_rule_suggestion(session: Session) -> None:
    from .export import profiles as prof

    prof.set_setting(session, SETTING_SUGGEST_SORT_COMPILATION, True)


def missing_suggested_rules(session: Session) -> list[str]:
    """The suggested rule types the Common pipeline does not have; empty once dismissed."""
    from .export import profiles as prof

    if prof.get_setting(session, SETTING_SUGGEST_SORT_COMPILATION, False):
        return []
    have = {r.type for r in common_rules(session)}
    return [t for t in SUGGESTED_RULES if t not in have]


def add_suggested_rules(session: Session) -> list[Rule]:
    """Insert the missing ``compilation`` and ``sort_tags`` right after the Common ``tag_whitelist``
    (so the whitelist does not strip what they write); else before the first ``check_*``; else at
    the end. Enabled, default parameters. Marks the suggestion as handled."""
    missing = set(missing_suggested_rules(session))
    rules = common_rules(session)
    order = [r for r in rules]
    pos = len(order)
    wl = [i for i, r in enumerate(order) if r.type == "tag_whitelist"]
    if wl:
        pos = wl[-1] + 1
    else:
        chk = [i for i, r in enumerate(order) if r.type.startswith("check_")]
        if chk:
            pos = chk[0]
    new: list[Rule] = []
    for t in ("compilation", "sort_tags"):
        if t not in missing:
            continue
        rt = get_rule_type(t)
        assert rt is not None
        r = Rule(provider_id=None, pipeline=COMMON, position=0, type=t, params=rt.params_model().model_dump())
        new.append(r)
    for i, r in enumerate(new):
        after = pos + i
        if r.type == "sort_tags":
            after = max([after, *(j + 1 for j, existing in enumerate(order) if existing.type == "compute_totals")])
        order.insert(after, r)
    for i, r in enumerate(order):
        r.position = i
        session.add(r)
    session.commit()
    dismiss_rule_suggestion(session)
    for r in new:
        session.refresh(r)
    return new


# ------------------------------------------------------------------ loading


def resolve_params(rule_type: str, params: dict[str, Any], date_precision: str, schema: tag_schema.Schema | None = None) -> dict[str, Any]:
    """The params a rule runs with: the stored ones plus what the global settings dictate: the tag schema for a rule that
    follows it (DESIGN 18.16) and the DATE precision for ``normalize_date`` (DESIGN 18.17)."""
    if schema is not None:
        params = tag_schema.resolve_params(rule_type, params, schema)
    if rule_type == "normalize_date":
        return {**params, "date_precision": date_precision}
    return params


def spec_of(rule: Rule, date_precision: str = DEFAULT_PRECISION, schema: tag_schema.Schema | None = None) -> RuleSpec:
    return RuleSpec(rule.type, resolve_params(rule.type, dict(rule.params), date_precision, schema), rule.enabled, rule.id)


def common_rules(session: Session) -> list[Rule]:
    return list(
        session.exec(
            select(Rule).where(Rule.pipeline == COMMON).order_by(col(Rule.position), col(Rule.id))
        ).all()
    )


def provider_rules(session: Session, provider_id: int) -> list[Rule]:
    return list(
        session.exec(
            select(Rule)
            .where(Rule.provider_id == provider_id)
            .order_by(col(Rule.position), col(Rule.id))
        ).all()
    )


@dataclass
class PipelineBook:
    """All providers + rules loaded once (cheap enough for per-request use)."""

    providers: dict[int, Provider]
    rules: dict[int, list[RuleSpec]]
    common: list[RuleSpec]

    def uses_common(self, provider_id: int | None) -> bool:
        return provider_id is None or provider_id not in self.providers or self.providers[provider_id].use_common

    def pipeline_for(self, provider_id: int | None) -> list[RuleSpec]:
        prov = self.providers.get(provider_id) if provider_id is not None else None
        out = list(self.rules.get(prov.id, [])) if prov and prov.id is not None else []
        if self.uses_common(provider_id):
            out += self.common
        return out


def load_book(session: Session) -> PipelineBook:
    providers = {
        p.id: p
        for p in session.exec(select(Provider).order_by(col(Provider.position), col(Provider.id))).all()
        if p.id is not None
    }
    by_provider: dict[int, list[RuleSpec]] = defaultdict(list)
    common: list[RuleSpec] = []
    precision = get_date_precision(session)
    schema = tag_schema.get_schema(session)
    for r in session.exec(select(Rule).order_by(col(Rule.position), col(Rule.id))).all():
        if r.pipeline == COMMON:
            common.append(spec_of(r, precision, schema))
        elif r.provider_id is not None:
            by_provider[r.provider_id].append(spec_of(r, precision, schema))
    return PipelineBook(providers, dict(by_provider), common)


# ------------------------------------------------------------------ detection (DESIGN 4.4, 14.10)

# Each piece of evidence contributes ``weight * fraction`` (the fraction of the album's tracks, or 1
# for a name that matches), and the pieces combine like independent odds: score = 1 - prod(1 - c).
# A tag the store writes into its files is the strongest sign; a file name pattern is common to
# several stores ("01 - Title"), so on its own it never reaches the default threshold.
W_TAG = 0.8
W_FILE = 0.5
W_FOLDER = 0.4
W_ZIP = 0.4
SETTING_THRESHOLD = "detect_threshold"
SETTING_MARGIN = "detect_margin"
DEFAULT_THRESHOLD = 0.7  # one tag hint on every track (0.8) passes; file names alone (0.5) do not
DEFAULT_MARGIN = 0.2  # the runner-up must stay clearly behind


@dataclass
class Evidence:
    kind: str  # tag | file | folder | zip
    contribution: float
    text: Any  # short reason (a message), e.g. "tag COMMENT: bandcamp.com"


@dataclass
class Detection:
    provider_id: int | None
    score: float
    reason: Any
    auto: bool  # certain enough to be assigned without asking
    runner_up: float = 0.0


def _search(rx: str, text: str) -> re.Match[str] | None:
    try:
        return re.search(rx, text, re.IGNORECASE)
    except re.error:
        return None


def _matches(rx: str, text: str) -> bool:
    return _search(rx, text) is not None


def _short(text: str, n: int = 40) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def provider_evidence(ctx: AlbumContext, provider: Provider, rules: list[RuleSpec]) -> list[Evidence]:
    """Every sign that the album comes from ``provider``, strongest first."""
    out: list[Evidence] = []
    n = len(ctx.tracks)
    if n == 0:
        return out
    hints = {**EMPTY_HINTS, **(provider.hints or {})}
    for h in hints["tags"]:
        key, rx = str(h.get("key") or ""), str(h.get("regex") or "")
        if not rx:
            continue
        hits, sample = 0, ""
        for t in ctx.tracks:
            values = T.get_values(t.tags, key) if key else [v for vs in t.tags.values() for v in vs]
            for v in values:
                m = _search(rx, v)
                if m is not None:
                    hits += 1
                    sample = sample or m.group(0)
                    break
        if hits:
            ev = (Msg("prov.ev_tag", key=key.upper(), sample=_short(sample.lower())) if key
                  else Msg("prov.ev_tag_any", sample=_short(sample.lower())))
            out.append(Evidence("tag", W_TAG * hits / n, ev))
    file_best, file_text = 0.0, None
    if hints["file_regex"]:
        hits = sum(1 for t in ctx.tracks if _matches(hints["file_regex"], t.stem))
        if hits:
            file_best, file_text = hits / n, Msg("prov.ev_file", regex=_short(hints["file_regex"]))
    rt = get_rule_type("tag_from_path")
    for spec in rules:
        if spec.type != "tag_from_path" or not spec.enabled or rt is None:
            continue
        try:
            params = FromPathParams(**spec.params)
        except Exception:  # noqa: BLE001 - invalid rule simply scores 0
            continue
        frac = sum(1 for t in ctx.tracks if match_track(params, t) is not None) / n
        if frac > file_best:
            file_best, file_text = frac, Msg("prov.ev_file_rules")
    if file_best > 0:
        out.append(Evidence("file", W_FILE * file_best, file_text))
    if hints["folder_regex"] and (m := _search(hints["folder_regex"], ctx.folder_rel)):
        out.append(Evidence("folder", W_FOLDER, Msg("prov.ev_folder", text=_short(m.group(0)))))
    if hints["zip_regex"] and ctx.zip_name and _matches(hints["zip_regex"], ctx.zip_name):
        out.append(Evidence("zip", W_ZIP, Msg("prov.ev_zip", name=_short(ctx.zip_name))))
    out.sort(key=lambda e: -e.contribution)
    return out


def combine(evidence: list[Evidence]) -> float:
    rest = 1.0
    for e in evidence:
        rest *= 1.0 - min(1.0, e.contribution)
    return round(1.0 - rest, 4)


def provider_score(ctx: AlbumContext, provider: Provider, rules: list[RuleSpec]) -> float:
    return combine(provider_evidence(ctx, provider, rules))


def get_detect_params(session: Session) -> tuple[float, float]:
    from .export import profiles as prof

    def num(key: str, default: float) -> float:
        v = prof.get_setting(session, key)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 1 else default

    return num(SETTING_THRESHOLD, DEFAULT_THRESHOLD), num(SETTING_MARGIN, DEFAULT_MARGIN)


def validate_fraction(v: Any, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 1:
        raise LocalizedValueError(Msg("prov.fraction", what=what))
    return round(float(v), 2)


def detect(
    ctx: AlbumContext,
    book: PipelineBook,
    threshold: float = DEFAULT_THRESHOLD,
    margin: float = DEFAULT_MARGIN,
) -> Detection:
    """Best provider for the album. ``auto`` when its score reaches ``threshold`` and beats the
    runner-up by ``margin``; a tie never gives a provider at all."""
    scored: list[tuple[float, int, list[Evidence]]] = []
    for pid, p in book.providers.items():
        ev = provider_evidence(ctx, p, book.rules.get(pid, []))
        sc = combine(ev)
        if sc > 0:
            scored.append((sc, pid, ev))
    if not scored:
        return Detection(None, 0.0, "", False)
    scored.sort(key=lambda x: (-x[0], x[1]))
    top = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    if top[0] == second:
        return Detection(None, 0.0, "", False, second)
    reason = join([e.text for e in top[2][:2]], sep=", ") if top[2] else ""
    return Detection(top[1], top[0], reason, top[0] >= threshold and top[0] - second >= margin, second)


def suggest(ctx: AlbumContext, book: PipelineBook) -> tuple[int | None, float]:
    """(provider_id, score) of the best provider if score > 0 and there is no tie, else (None, 0)."""
    d = detect(ctx, book)
    return d.provider_id, d.score
