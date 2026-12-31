"""Settings import/export as one versioned JSON document (providers, rules, profiles, ...)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import update
from sqlmodel import Session, col, select

from ..db.models import (
    Album,
    AppSetting,
    EncoderProfile,
    ExportProfile,
    MediaServer,
    NotificationTarget,
    Provider,
    Rule,
)
from ..i18n import LocalizedValueError, Msg, error_msg, join, validation_msg
from ..settings import Settings
from . import (
    archive_rules,
    backup,
    eq_presets,
    general,
    history,
    hooks,
    intl_compose,
    intl_import,
    markets,
    purchases,
    tag_formats,
    tag_schema,
)
from . import media_servers as ms
from . import notifications as nt
from . import providers as providers_mod
from .eq_presets import EqPreset
from .export import destinations as dst
from .export import profiles as prof
from .providers import COMMON, EMPTY_AUTO, EMPTY_HINTS, auto_of, normalize_auto, normalize_hints
from .rules import get_rule_type
from .rules.pipeline import format_validation_error

FORMAT = "flacflow-settings"
VERSION = 1
Mode = Literal["replace", "merge"]


class ImportInvalid(LocalizedValueError):
    def __init__(self, errors: list[Any]) -> None:
        super().__init__(join(errors))
        self.errors = errors


# ------------------------------------------------------------------ export


def _rule_doc(r: Rule) -> dict[str, Any]:
    return {"type": r.type, "params": r.params, "enabled": r.enabled}


def _notification_doc(t: NotificationTarget, include_secrets: bool) -> dict[str, Any]:
    cfg = t.config or {}
    d: dict[str, Any] = {"name": t.name, "kind": t.kind, "enabled": t.enabled,
                         "events": list(t.events or []), "url": cfg.get("url", "")}
    if t.kind == "ntfy":
        d.update(topic=cfg.get("topic", ""), priority=cfg.get("priority", 3))
    elif t.kind == "gotify":
        d["priority"] = cfg.get("priority", 5)
    else:
        d["template"] = cfg.get("template", nt.DEFAULT_TEMPLATE)
    if include_secrets:
        if t.kind in ("ntfy", "gotify"):
            d["token"] = cfg.get("token", "")
        else:
            d["headers"] = dict(cfg.get("headers") or {})
    return d


def _media_server_doc(x: MediaServer, include_secrets: bool) -> dict[str, Any]:
    cfg = x.config or {}
    d: dict[str, Any] = {"name": x.name, "kind": x.kind, "enabled": x.enabled, "url": cfg.get("url", ""),
                         "destinations": list(x.destinations or []), "path_map": list(x.path_map or []),
                         "timeout": x.timeout}
    if x.kind == "navidrome":
        d["username"] = cfg.get("username", "")
    else:
        d["scan"] = cfg.get("scan", "partial")
    if x.kind == "plex":
        d["sections"] = list(cfg.get("sections") or [])
    if include_secrets:
        d["secret"] = cfg.get("secret", "")
    return d


def _hints_doc(p: Provider) -> dict[str, Any]:
    try:
        return normalize_hints(p.hints)
    except ValueError:
        return dict(EMPTY_HINTS)


def _auto_doc(p: Provider, names: dict[int | None, str]) -> dict[str, Any]:
    a = auto_of(p)
    return {
        **({"assisted": True} if a.get("assisted") else {}),
        "enabled": a["enabled"], "allow_warnings": a["allow_warnings"],
        "export_profile": names.get(a["export_profile_id"]), "cleanup": a["cleanup"],
    }


def export_document(
    session: Session, settings: Settings, include_secrets: bool = False
) -> dict[str, Any]:
    providers = session.exec(
        select(Provider).order_by(col(Provider.position), col(Provider.id))
    ).all()
    rules = session.exec(select(Rule).order_by(col(Rule.position), col(Rule.id))).all()
    by_prov: dict[int, list[Rule]] = {}
    common: list[Rule] = []
    for r in rules:
        if r.pipeline == COMMON:
            common.append(r)
        elif r.provider_id is not None:
            by_prov.setdefault(r.provider_id, []).append(r)
    encoders = session.exec(select(EncoderProfile).order_by(col(EncoderProfile.id))).all()
    enc_names = {e.id: e.name for e in encoders}
    exports = session.exec(select(ExportProfile).order_by(col(ExportProfile.id))).all()
    out_exports = []
    for p in exports:
        mp3 = prof.Mp3Config(**p.mp3).model_dump()
        enc_id = mp3.pop("encoder_profile_id", None)
        mp3["encoder_profile"] = enc_names.get(enc_id)
        out_exports.append(
            {"name": p.name, "flac": prof.FlacConfig(**p.flac).model_dump(), "mp3": mp3,
             "opus": prof.OpusConfig(**(p.opus or {})).model_dump(),
             "flac_lite": prof.FlacLiteConfig(**(p.flac_lite or {})).model_dump()}
        )
    enc_docs = []
    for e in encoders:
        d = prof.encoder_view(e)
        d.pop("id")
        enc_docs.append(d)
    return {
        "format": FORMAT,
        "version": VERSION,
        "general": {
            **prof.path_options(session),
            "dots_only": prof.dots_only(session),
            "disc_regex": general.get_disc_regex(session, settings),
            "cover_names": general.get_cover_names(session),
            "dsd_rate": general.get_dsd_rate(session),
            "intl_format": general.get_intl_format(session),
            "intl_import_mode": intl_import.get_mode(session),
            "edition_markets": general.edition_markets(session),
            "edition_duration_percent": general.duration_percent(session),
            "edition_suffixes": list(general.edition_suffixes(session)),
            "intl_preference": general.get_intl_preference(session),
            "album_fields": general.get_album_fields(session),
            "date_precision": tag_formats.get_date_precision(session),
            "tag_schema": tag_schema.get_schema(session),
            "cover_min_side": general.get_cover_min_side(session),
            "archive_dir": general.get_archive_dir(session),
            "archive_rules": archive_rules.get_rules(session),
            "purchases_interval_min": purchases.get_interval(session),
            "history_retention_days": history.get_retention_days(session),
            **backup.get_config(session),
            "detect_threshold": providers_mod.get_detect_params(session)[0],
            "detect_margin": providers_mod.get_detect_params(session)[1],
            "notification_language": nt.get_language(session),
        },
        "notifications": [
            _notification_doc(t, include_secrets)
            for t in session.exec(
                select(NotificationTarget).order_by(
                    col(NotificationTarget.position), col(NotificationTarget.id)
                )
            ).all()
        ],
        "media_servers": [
            _media_server_doc(x, include_secrets)
            for x in session.exec(
                select(MediaServer).order_by(col(MediaServer.position), col(MediaServer.id))
            ).all()
        ],
        "hooks": hooks.load(session),  # script names and their options: never a command or a path
        "eq_presets": [preset.model_dump() for preset in eq_presets.get(session).presets],
        "sanitize_replacements": prof.get_replacements(session),
        "providers": [
            {
                "name": p.name,
                "use_common": p.use_common,
                "hints": _hints_doc(p),
                "auto": _auto_doc(p, {x.id: x.name for x in exports}),
                "rules": [_rule_doc(r) for r in by_prov.get(p.id, [])],  # type: ignore[arg-type]
            }
            for p in providers
        ],
        "common_rules": [_rule_doc(r) for r in common],
        "encoder_profiles": enc_docs,
        "export_profiles": out_exports,
    }


# ------------------------------------------------------------------ validation


@dataclass
class Parsed:
    general: dict[str, Any] | None = None
    replacements: dict[str, str] | None = None
    providers: list[dict[str, Any]] | None = None
    common: list[dict[str, Any]] | None = None
    encoders: list[dict[str, Any]] | None = None
    exports: list[dict[str, Any]] | None = None
    notifications: list[dict[str, Any]] | None = None
    media_servers: list[dict[str, Any]] | None = None
    hooks: list[dict[str, Any]] | None = None
    eq_presets: list[EqPreset] | None = None
    errors: list[Any] = field(default_factory=list)
    warnings: list[Any] = field(default_factory=list)


PROCESSED_WARNING = Msg("imp.warn_processed")


def _rules(raw: Any, where: str, errors: list[Any]) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        errors.append(Msg("imp.rules_list", where=where))
        return []
    out = []
    for i, r in enumerate(raw):
        w = f"{where}[{i}]"
        if not isinstance(r, dict):
            errors.append(Msg("imp.rule_invalid", where=w))
            continue
        rt = get_rule_type(str(r.get("type")))
        if rt is None:
            errors.append(Msg("imp.rule_unknown", where=w, type=str(r.get("type"))))
            continue
        params = r.get("params", {})
        if not isinstance(params, dict):
            errors.append(Msg("imp.rule_params_obj", where=w, type=rt.type))
            continue
        try:
            norm = rt.params_model(**params).model_dump()
        except ValidationError as exc:
            errors.append(Msg("imp.rule_params", where=w, type=rt.type, error=format_validation_error(exc)))
            continue
        enabled = r.get("enabled", True)
        if not isinstance(enabled, bool):
            errors.append(Msg("imp.enabled_bool", where=w))
            continue
        out.append({"type": rt.type, "params": norm, "enabled": enabled})
    return out


def _names(items: list[Any], where: str, errors: list[Any]) -> None:
    seen: set[str] = set()
    for i, it in enumerate(items):
        n = it.get("name") if isinstance(it, dict) else None
        if not isinstance(n, str) or not n.strip():
            errors.append(Msg("imp.name_missing", where=where, i=i))
            continue
        key = n.strip().casefold()
        if key in seen:
            errors.append(Msg("imp.name_dup", where=where, name=n.strip()))
        seen.add(key)


def parse_document(doc: Any, settings: Settings) -> Parsed:
    """Validate a settings document; ``Parsed.errors`` lists every problem found."""
    p = Parsed()
    e = p.errors
    if not isinstance(doc, dict):
        e.append(Msg("imp.doc_object"))
        return p
    if doc.get("format") != FORMAT:
        e.append(Msg("imp.format_unknown", format=FORMAT))
        return p
    if doc.get("version") != VERSION:
        e.append(Msg("imp.version", version=repr(doc.get("version")), supported=VERSION))
        return p
    if "eq_presets" in doc:
        try:
            p.eq_presets = eq_presets.parse(doc["eq_presets"])
        except ValidationError as exc:
            e.append(Msg("imp.at", where="eq_presets", message=validation_msg(exc)))

    g = doc.get("general")
    if g is not None:
        if not isinstance(g, dict):
            e.append(Msg("imp.section_object", where="general"))
        else:
            out: dict[str, Any] = {}
            try:
                if "dots_only" in g:
                    out["dots_only"] = prof.validate_replacements({".": g["dots_only"]})["."]
                for key in prof.PATH_OPTIONS:
                    if key in g:
                        if not isinstance(g[key], bool):
                            raise LocalizedValueError(Msg("imp.path_bool", key=key))
                        out[key] = g[key]
                if "disc_regex" in g:
                    out["disc_regex"] = general.validate_disc_regex(g["disc_regex"])
                if "cover_names" in g:
                    out["cover_names"] = general.validate_cover_names(g["cover_names"])
                if "dsd_rate" in g:
                    out["dsd_rate"] = general.validate_dsd_rate(g["dsd_rate"])
                if "intl_format" in g:
                    out["intl_format"] = intl_compose.validate_format(g["intl_format"])
                if "intl_import_mode" in g:
                    out["intl_import_mode"] = intl_import.validate_mode(g["intl_import_mode"])
                if "edition_markets" in g:
                    out["edition_markets"] = markets.validate(g["edition_markets"])
                if "edition_suffixes" in g:
                    out["edition_suffixes"] = general.validate_suffixes(g["edition_suffixes"])
                if "edition_duration_percent" in g:
                    out["edition_duration_percent"] = general.validate_duration_percent(g["edition_duration_percent"])
                if "intl_preference" in g:
                    out["intl_preference"] = general.validate_intl_preference(g["intl_preference"])
                if "album_fields" in g:
                    out["album_fields"] = general.validate_album_fields(g["album_fields"])
                    if isinstance(g.get("tag_schema"), dict) and "album" in g["tag_schema"]:
                        out.pop("album_fields")  # the schema's own album list wins
                if "date_precision" in g:
                    out["date_precision"] = tag_formats.validate_precision(g["date_precision"])
                if "tag_schema" in g:
                    out["tag_schema"] = tag_schema.validate_schema(g["tag_schema"])
                    if "keep" not in g["tag_schema"]:
                        out["tag_schema"].pop("keep")
                    if isinstance(g["tag_schema"], dict) and "album" not in g["tag_schema"]:
                        out["tag_schema"].pop("album")  # an older document: the album list comes from album_fields
                if "cover_min_side" in g:
                    out["cover_min_side"] = general.validate_cover_min_side(g["cover_min_side"])
                if "archive_dir" in g:
                    if not isinstance(g["archive_dir"], str):
                        raise LocalizedValueError(Msg("imp.archive_text"))
                    out["archive_dir"] = g["archive_dir"].strip()  # checked in validate_against
                if "archive_rules" in g:
                    try:
                        out["archive_rules"] = archive_rules.validate_shape(g["archive_rules"])  # destinations: validate_against
                    except LocalizedValueError as exc:
                        raise LocalizedValueError(Msg("imp.archive_rules_invalid", error=exc.msg)) from exc
                if "purchases_interval_min" in g:
                    out["purchases_interval_min"] = purchases.validate_interval(
                        g["purchases_interval_min"]
                    )
                if "history_retention_days" in g:
                    out["history_retention_days"] = history.validate_retention_days(
                        g["history_retention_days"]
                    )
                for bk, check in backup.VALIDATORS.items():
                    if bk in g:
                        out[bk] = check(g[bk])
                for gk, what in (("detect_threshold", Msg("prov.what_threshold")),
                                 ("detect_margin", Msg("prov.what_margin"))):
                    if gk in g:
                        out[gk] = providers_mod.validate_fraction(g[gk], what)
                if "notification_language" in g:
                    out["notification_language"] = nt.validate_language(g["notification_language"])
                if "processed_dir" in g:
                    p.warnings.append(PROCESSED_WARNING)
            except ValueError as exc:
                e.append(Msg("imp.at", where="general", message=error_msg(exc)))
            p.general = out

    if "processed_dir" in doc and PROCESSED_WARNING not in p.warnings:
        p.warnings.append(PROCESSED_WARNING)

    notes = doc.get("notifications")
    if notes is not None:
        if not isinstance(notes, list):
            e.append(Msg("imp.section_list", where="notifications"))
        else:
            _names(notes, "notifications", e)
            p.notifications = []
            for i, n in enumerate(notes):
                n = n if isinstance(n, dict) else {}
                w = f"notifications[{i}] «{n.get('name')}»"
                try:
                    kind = n.get("kind")
                    cfg_in = {k: n.get(k) for k in ("url", "topic", "priority", "template", "token", "headers")
                              if n.get(k) is not None}
                    cfg = nt.clean_config(str(kind), cfg_in, None, require_secret=False)
                    events = nt.clean_events(n.get("events", []))
                    enabled = n.get("enabled", True)
                    if not isinstance(enabled, bool):
                        raise LocalizedValueError(Msg("imp.enabled_bool_short"))
                except ValueError as exc:
                    e.append(Msg("imp.at", where=w, message=error_msg(exc)))
                    continue
                has_secret = ("token" in n) if kind in ("ntfy", "gotify") else ("headers" in n)
                if not has_secret and kind == "gotify":
                    p.warnings.append(Msg("imp.warn_no_token", where=w))
                p.notifications.append({
                    "name": str(n.get("name", "")).strip(), "kind": kind, "enabled": enabled,
                    "events": events, "config": cfg, "has_secret": has_secret,
                })

    mservers = doc.get("media_servers")
    if mservers is not None:
        if not isinstance(mservers, list):
            e.append(Msg("imp.section_list", where="media_servers"))
        else:
            _names(mservers, "media_servers", e)
            p.media_servers = []
            for i, n in enumerate(mservers):
                n = n if isinstance(n, dict) else {}
                w = f"media_servers[{i}] «{n.get('name')}»"
                try:
                    kind = str(n.get("kind"))
                    cfg_in = {k: n.get(k) for k in ("url", "username", "secret", "scan", "sections")
                              if n.get(k) is not None}
                    cfg = ms.clean_config(kind, cfg_in, None, require_secret=False)
                    dests = ms.clean_destinations(n.get("destinations", list(prof.DESTINATIONS)))
                    pmap = ms.clean_path_map(n.get("path_map"))
                    timeout = ms.clean_timeout(n.get("timeout", ms.DEFAULT_TIMEOUT))
                    enabled = n.get("enabled", True)
                    if not isinstance(enabled, bool):
                        raise LocalizedValueError(Msg("imp.enabled_bool_short"))
                except ValueError as exc:
                    e.append(Msg("imp.at", where=w, message=error_msg(exc)))
                    continue
                has_secret = "secret" in n
                if not has_secret:
                    p.warnings.append(Msg("imp.warn_no_secret", where=w))
                p.media_servers.append({
                    "name": str(n.get("name", "")).strip(), "kind": kind, "enabled": enabled,
                    "config": cfg, "destinations": dests, "path_map": pmap, "timeout": timeout,
                    "has_secret": has_secret,
                })

    hk = doc.get("hooks")
    if hk is not None:
        if not isinstance(hk, list):
            e.append(Msg("imp.section_list", where="hooks"))
        else:
            # DESIGN 17.10: only script names and options; a script that is not in this
            # installation's hooks folder stays in the list but disabled (with a warning)
            have = set(hooks.list_scripts(settings))
            p.hooks = []
            seen_h: set[str] = set()
            for i, h in enumerate(hk):
                w = f"hooks[{i}]"
                try:
                    item = hooks.HookIn(**(h if isinstance(h, dict) else {"script": None})).model_dump()
                except ValidationError as exc:
                    e.append(Msg("imp.at", where=w, message=format_validation_error(exc)))
                    continue
                if item["script"] in seen_h:
                    e.append(Msg("imp.at", where=w, message=Msg("hooks.v.duplicate", script=item["script"])))
                    continue
                seen_h.add(item["script"])
                if item["script"] not in have:
                    if item["enabled"]:
                        p.warnings.append(Msg("imp.warn_hook_missing", script=item["script"]))
                    item["enabled"] = False
                p.hooks.append(item)

    rep = doc.get("sanitize_replacements")
    if rep is not None:
        try:
            if not isinstance(rep, dict):
                raise LocalizedValueError(Msg("imp.replacements_obj"))
            p.replacements = prof.validate_replacements(rep)
        except ValueError as exc:
            e.append(Msg("imp.at", where="sanitize_replacements", message=error_msg(exc)))

    provs = doc.get("providers")
    if provs is not None:
        if not isinstance(provs, list):
            e.append(Msg("imp.section_list", where="providers"))
        else:
            _names(provs, "providers", e)
            p.providers = []
            for i, pr in enumerate(provs):
                if not isinstance(pr, dict):
                    e.append(Msg("imp.provider_invalid", i=i))
                    continue
                w = f"providers[{i}] «{pr.get('name')}»"
                try:
                    hints = normalize_hints(pr.get("hints"))
                except ValueError as exc:
                    e.append(Msg("imp.at", where=f"{w}.hints", message=error_msg(exc)))
                    hints = dict(EMPTY_HINTS)
                auto_raw = pr.get("auto") or {}
                auto: dict[str, Any] = {**EMPTY_AUTO, "export_profile": None}
                try:
                    chk = normalize_auto({k: v for k, v in auto_raw.items() if k != "export_profile"}
                                         if isinstance(auto_raw, dict) else auto_raw)
                    name = auto_raw.get("export_profile") if isinstance(auto_raw, dict) else None
                    if name is not None and not isinstance(name, str):
                        raise LocalizedValueError(Msg("imp.export_profile_name"))
                    auto = {**({"assisted": True} if chk.get("assisted") else {}), "enabled": chk["enabled"], "allow_warnings": chk["allow_warnings"],
                            "cleanup": chk["cleanup"], "export_profile": name}
                except ValueError as exc:
                    e.append(Msg("imp.at", where=f"{w}.auto", message=error_msg(exc)))
                use_common = pr.get("use_common", True)
                if not isinstance(use_common, bool):
                    e.append(Msg("imp.use_common_bool", where=w))
                    use_common = True
                p.providers.append(
                    {
                        "name": str(pr.get("name", "")).strip(),
                        "use_common": use_common,
                        "hints": hints,
                        "auto": auto,
                        "rules": _rules(pr.get("rules", []), f"{w}.rules", e),
                    }
                )

    if doc.get("common_rules") is not None:
        p.common = _rules(doc["common_rules"], "common_rules", e)

    encs = doc.get("encoder_profiles")
    if encs is not None:
        if not isinstance(encs, list):
            e.append(Msg("imp.section_list", where="encoder_profiles"))
        else:
            _names(encs, "encoder_profiles", e)
            p.encoders = []
            for i, ep in enumerate(encs):
                try:
                    p.encoders.append(prof.EncoderProfileIn(**(ep if isinstance(ep, dict) else {})).model_dump())
                except ValidationError as exc:
                    e.append(Msg("imp.at", where=f"encoder_profiles[{i}]", message=format_validation_error(exc)))

    guard = dst.Guard(settings)
    exps = doc.get("export_profiles")
    if exps is not None:
        if not isinstance(exps, list):
            e.append(Msg("imp.section_list", where="export_profiles"))
        else:
            _names(exps, "export_profiles", e)
            p.exports = []
            for i, xp in enumerate(exps):
                xp = xp if isinstance(xp, dict) else {}
                mp3 = dict(xp.get("mp3") or {})
                enc_name = mp3.pop("encoder_profile", None)
                mp3.pop("encoder_profile_id", None)
                if enc_name is not None and not isinstance(enc_name, str):
                    e.append(Msg("imp.encoder_name", i=i))
                    enc_name = None
                try:
                    m = prof.ExportProfileIn(name=xp.get("name", ""), flac=xp.get("flac") or {}, mp3=mp3,
                                         opus=xp.get("opus") or {},
                                         flac_lite=xp.get("flac_lite") or {})
                except ValidationError as exc:
                    e.append(Msg("imp.at", where=f"export_profiles[{i}] «{xp.get('name')}»", message=format_validation_error(exc)))
                    continue
                d = m.model_dump()
                for dest in prof.DESTINATIONS:
                    # base paths are machine specific: an unusable one falls back to the default
                    # of this installation, with a warning (the document stays portable)
                    if dest in ("opus", "flac_lite") and not d[dest]["base_path"]:
                        continue  # phone / FLAC ridotto without a folder: the default here (if any) or a choice later
                    base, err = dst.validate_base(settings, guard, d[dest]["base_path"], dest)
                    if base is None:
                        default, _ = dst.validate_base(settings, guard, "", dest)
                        d[dest]["base_path"] = str(default or settings.default_base_opt(dest) or "")
                        p.warnings.append(Msg("imp.warn_base", name=str(xp.get("name")), label=prof.dest_label(dest), error=err, path=d[dest]["base_path"]))
                    else:
                        d[dest]["base_path"] = str(base)
                d["mp3"].pop("encoder_profile_id", None)
                d["encoder_profile"] = enc_name
                p.exports.append(d)
    return p


def validate_against(session: Session, p: Parsed, mode: Mode, settings: Settings | None = None) -> None:
    """Cross-checks that need the current DB (encoder references, minimum content, archive
    folder). An archive folder that cannot be used on this installation is dropped with a warning
    (the document stays portable, like base paths)."""
    e = p.errors
    if p.eq_presets is not None and mode == "merge":
        merged = eq_presets.merge(eq_presets.get(session).presets, p.eq_presets)
        if len(merged) > eq_presets.MAX_PRESETS:
            e.append(Msg("eq_presets.merge_limit", max=eq_presets.MAX_PRESETS))
    if settings is not None and p.general and p.general.get("archive_dir"):
        raw = p.general["archive_dir"]
        guard = dst.archive_guard(settings, session)
        if p.exports:  # the incoming profiles' base paths must stay clear of the archive too
            guard = dst.Guard(
                settings,
                extra=dst.export_extras(
                    settings,
                    [*dst.export_base_paths(session),
                     *(x[d]["base_path"] for x in p.exports for d in prof.DESTINATIONS)],
                ),
                with_archive=False,
            )
        resolved, err = dst.validate_archive_dir(settings, guard, raw)
        if err:
            p.general["archive_dir"] = ""
            p.warnings.append(Msg("imp.warn_archive", path=raw, error=err))
        else:
            p.general["archive_dir"] = str(resolved)
    if settings is not None and p.general and p.general.get("archive_rules"):
        incoming = [x[d]["base_path"] for x in (p.exports or []) for d in prof.DESTINATIONS]
        kept, warns = archive_rules.split_valid(session, settings, p.general["archive_rules"], incoming or None)
        p.general["archive_rules"] = kept
        p.warnings.extend(warns)
    if mode == "replace":
        if p.encoders is not None and not p.encoders:
            e.append(Msg("imp.need_encoder"))
        if p.exports is not None and not p.exports:
            e.append(Msg("imp.need_export"))
    if p.exports:
        if mode == "replace" and p.encoders is not None:
            known = {x["name"] for x in p.encoders}
        else:
            known = {x.name for x in session.exec(select(EncoderProfile)).all()}
            known |= {x["name"] for x in (p.encoders or [])}
        for x in p.exports:
            if x["encoder_profile"] is not None and x["encoder_profile"] not in known:
                e.append(Msg("imp.encoder_missing", name=x["name"], encoder=x["encoder_profile"]))


# ------------------------------------------------------------------ preview / apply


def _diff(existing: list[str], incoming: list[str], mode: Mode) -> dict[str, list[str]]:
    ex = set(existing)
    return {
        "added": [n for n in incoming if n not in ex],
        "replaced": [n for n in incoming if n in ex],
        "removed": [n for n in existing if n not in set(incoming)] if mode == "replace" else [],
    }


def preview(session: Session, p: Parsed, mode: Mode, settings: Settings) -> dict[str, Any]:
    out: dict[str, Any] = {"mode": mode, "sections": {}, "warnings": list(p.warnings)}
    sec = out["sections"]
    if p.providers is not None:
        existing = session.exec(select(Provider).order_by(col(Provider.position))).all()
        d = _diff([x.name for x in existing], [x["name"] for x in p.providers], mode)
        sec["providers"] = d
        gone = {x.id for x in existing if x.name in d["removed"]}
        n = 0
        if gone:
            n = len(
                session.exec(select(Album.id).where(col(Album.provider_id).in_(gone))).all()
            )
        out["albums_losing_provider"] = n
        d["rules"] = sum(len(x["rules"]) for x in p.providers)
    if p.common is not None:
        cur = len(session.exec(select(Rule).where(Rule.pipeline == COMMON)).all())
        keep = mode == "merge" and not p.common
        sec["common"] = {"current": cur, "incoming": len(p.common), "action": "kept" if keep else "replaced"}
    if p.encoders is not None:
        sec["encoder_profiles"] = _diff(
            [x.name for x in session.exec(select(EncoderProfile).order_by(col(EncoderProfile.id))).all()],
            [x["name"] for x in p.encoders],
            mode,
        )
    if p.exports is not None:
        sec["export_profiles"] = _diff(
            [x.name for x in session.exec(select(ExportProfile).order_by(col(ExportProfile.id))).all()],
            [x["name"] for x in p.exports],
            mode,
        )
    if p.notifications is not None:
        sec["notifications"] = _diff(
            [x.name for x in session.exec(select(NotificationTarget)).all()],
            [x["name"] for x in p.notifications],
            mode,
        )
    if p.media_servers is not None:
        sec["media_servers"] = _diff(
            [x.name for x in session.exec(select(MediaServer)).all()],
            [x["name"] for x in p.media_servers],
            mode,
        )
    if p.hooks is not None:
        sec["hooks"] = _diff(
            [x["script"] for x in hooks.load(session)], [x["script"] for x in p.hooks], mode
        )
    if p.eq_presets is not None:
        sec["eq_presets"] = eq_presets.changes(eq_presets.get(session).presets, p.eq_presets, mode == "replace")
    if p.replacements is not None:
        cur = prof.get_replacements(session)
        new = {**cur, **p.replacements} if mode == "merge" else p.replacements
        sec["sanitize_replacements"] = {
            "changed": sorted(k for k in set(cur) | set(new) if cur.get(k) != new.get(k))
        }
    if p.general is not None:
        cur_g = {**general.view(session, settings), **prof.path_options(session), "dots_only": prof.dots_only(session)}
        sec["general"] = {
            "changes": [
                {"key": k, "old": cur_g.get(k), "new": v}
                for k, v in p.general.items()
                if cur_g.get(k) != v
            ]
        }
    return out


def _put(session: Session, key: str, value: Any) -> None:
    row = session.get(AppSetting, key) or AppSetting(key=key)
    row.value = value
    session.add(row)


def _replace_rules(session: Session, provider_id: int | None, pipeline: str, rules: list[dict[str, Any]]) -> None:
    q = select(Rule).where(Rule.pipeline == pipeline)
    q = q.where(Rule.provider_id == provider_id) if provider_id is not None else q.where(col(Rule.provider_id).is_(None))
    for r in session.exec(q).all():
        session.delete(r)
    session.flush()
    for pos, r in enumerate(rules):
        session.add(
            Rule(provider_id=provider_id, pipeline=pipeline, position=pos, type=r["type"],
                 params=r["params"], enabled=r["enabled"])
        )


def _apply_notifications(session: Session, items: list[dict[str, Any]], mode: Mode) -> None:
    existing = {x.name: x for x in session.exec(select(NotificationTarget)).all()}
    incoming = {x["name"] for x in items}
    if mode == "replace":
        for name, row in existing.items():
            if name not in incoming:
                session.delete(row)
        session.flush()
    pos = max((x.position for x in existing.values()), default=-1) + 1
    for d in items:
        row = existing.get(d["name"])
        cfg = dict(d["config"])
        enabled = d["enabled"]
        if row is None:
            row = NotificationTarget(name=d["name"], position=pos)
            pos += 1
        elif (not d["has_secret"] and row.kind == d["kind"]
              and nt.same_origin((row.config or {}).get("url"), cfg.get("url"))):
            old = row.config or {}
            if d["kind"] in ("ntfy", "gotify"):
                cfg["token"] = old.get("token", "")
            else:
                cfg["headers"] = dict(old.get("headers") or {})
        if d["kind"] == "gotify" and not cfg.get("token"):
            enabled = False
        row.kind, row.enabled, row.config, row.events = d["kind"], enabled, cfg, d["events"]
        session.add(row)


def _apply_media_servers(session: Session, items: list[dict[str, Any]], mode: Mode) -> None:
    existing = {x.name: x for x in session.exec(select(MediaServer)).all()}
    incoming = {x["name"] for x in items}
    if mode == "replace":
        for name, row in existing.items():
            if name not in incoming:
                session.delete(row)
        session.flush()
    pos = max((x.position for x in existing.values()), default=-1) + 1
    for d in items:
        row = existing.get(d["name"])
        cfg = dict(d["config"])
        enabled = d["enabled"]
        if row is None:
            row = MediaServer(name=d["name"], position=pos)
            pos += 1
            if not cfg.get("secret"):
                enabled = False
        elif not d["has_secret"] and row.kind == d["kind"]:  # the file carries no secrets: keep ours
            old = row.config or {}
            if ms.same_origin(old.get("url"), cfg.get("url")):
                cfg["secret"] = old.get("secret", "")
            else:  # another server: our secret must not go there; the user enters it again
                cfg["secret"] = ""
                enabled = False
        row.kind, row.enabled, row.config = d["kind"], enabled, cfg
        row.destinations, row.path_map, row.timeout = d["destinations"], d["path_map"], d["timeout"]
        session.add(row)


def apply(session: Session, p: Parsed, mode: Mode) -> None:
    """Apply a validated document. Does NOT commit: the caller owns the transaction."""
    auto_rows: dict[str, tuple[Provider, dict[str, Any]]] = {}
    if p.providers is not None:
        existing = {x.name: x for x in session.exec(select(Provider)).all()}
        incoming = {x["name"] for x in p.providers}
        if mode == "replace":
            for name, row in existing.items():
                if name not in incoming:
                    session.exec(update(Album).where(Album.provider_id == row.id).values(provider_id=None))  # type: ignore[call-overload]
                    _replace_rules(session, row.id, "provider", [])
                    session.delete(row)
            session.flush()
        next_pos = max((x.position for x in existing.values()), default=-1) + 1
        for i, d in enumerate(p.providers):
            row = existing.get(d["name"])
            if row is None:
                row = Provider(name=d["name"], position=i if mode == "replace" else next_pos)
                if mode == "merge":
                    next_pos += 1
            elif mode == "replace":
                row.position = i
            row.use_common = d["use_common"]
            row.hints = d["hints"]
            session.add(row)
            session.flush()
            auto_rows[row.name] = (row, d["auto"])
            _replace_rules(session, row.id, "provider", d["rules"])
    if p.common is not None and not (mode == "merge" and not p.common):
        _replace_rules(session, None, COMMON, p.common)

    enc_ids: dict[str, int] = {}
    if p.encoders is not None:
        if mode == "replace":
            for row in session.exec(select(EncoderProfile)).all():
                session.delete(row)
            session.flush()
        existing_e = {x.name: x for x in session.exec(select(EncoderProfile)).all()}
        for d in p.encoders:
            row = existing_e.get(d["name"]) or EncoderProfile(name=d["name"])
            for k, v in d.items():
                setattr(row, k, v)
            session.add(row)
            session.flush()
            enc_ids[row.name] = row.id  # type: ignore[assignment]
    for x in session.exec(select(EncoderProfile)).all():
        enc_ids.setdefault(x.name, x.id)  # type: ignore[arg-type]

    if p.exports is not None:
        if mode == "replace":
            for row in session.exec(select(ExportProfile)).all():
                session.delete(row)
            session.flush()
        existing_x = {x.name: x for x in session.exec(select(ExportProfile)).all()}
        for i, d in enumerate(p.exports):
            row = existing_x.get(d["name"]) or ExportProfile(name=d["name"], position=i)
            row.flac = d["flac"]
            row.opus = d["opus"]
            row.flac_lite = d["flac_lite"]
            row.mp3 = {**d["mp3"], "encoder_profile_id": enc_ids.get(d["encoder_profile"] or "")}
            session.add(row)
    # the automatic mode names its export profile: resolved now that the profiles are in place
    profile_ids = {x.name: x.id for x in session.exec(select(ExportProfile)).all()}
    for row, a in auto_rows.values():
        pid = profile_ids.get(a["export_profile"] or "")
        row.auto = {
            **({"assisted": True} if a.get("assisted") else {}),
            "enabled": a["enabled"] and (a["export_profile"] is None or pid is not None),
            "allow_warnings": a["allow_warnings"], "export_profile_id": pid, "cleanup": a["cleanup"],
        }
        session.add(row)
    for row in session.exec(select(Provider)).all():  # providers left alone: no dangling profile
        a = auto_of(row)
        if a["export_profile_id"] is not None and a["export_profile_id"] not in set(profile_ids.values()):
            row.auto = {**a, "export_profile_id": None, "enabled": False}
            session.add(row)
    # untouched export profiles must not point to encoders that no longer exist
    valid = set(enc_ids.values())
    for row in session.exec(select(ExportProfile)).all():
        if row.mp3.get("encoder_profile_id") not in valid and row.mp3.get("encoder_profile_id") is not None:
            row.mp3 = {**row.mp3, "encoder_profile_id": None}
            session.add(row)

    if p.notifications is not None:
        _apply_notifications(session, p.notifications, mode)
    if p.media_servers is not None:
        _apply_media_servers(session, p.media_servers, mode)

    if p.hooks is not None:
        if mode == "merge":
            incoming = {x["script"] for x in p.hooks}
            _put(session, hooks.SETTING, [*[x for x in hooks.load(session) if x["script"] not in incoming], *p.hooks])
        else:
            _put(session, hooks.SETTING, p.hooks)  # (no commit here: the import is one transaction)
    if p.eq_presets is not None:
        current = eq_presets.get(session)
        incoming = eq_presets.merge(current.presets, p.eq_presets) if mode == "merge" else p.eq_presets
        eq_presets.stage(session, current, incoming)
    if p.replacements is not None:
        table = {**prof.get_replacements(session), **p.replacements} if mode == "merge" else p.replacements
        _put(session, prof.SETTING_REPLACEMENTS, table)
    if p.general:
        keys = {
            **{key: key for key in prof.PATH_OPTIONS},
            "dots_only": "dots_only",
            "disc_regex": general.SETTING_DISC_REGEX,
            "cover_names": general.SETTING_COVER_NAMES,
            "dsd_rate": general.SETTING_DSD_RATE,
            "intl_format": intl_compose.SETTING_FORMAT,
            "intl_import_mode": intl_import.SETTING,
            "edition_markets": markets.KEY,
            "edition_duration_percent": general.SETTING_DURATION_PERCENT,
            "edition_suffixes": general.SETTING_EDITION_SUFFIXES,
            "intl_preference": general.SETTING_INTL_PREFERENCE,
            "date_precision": tag_formats.SETTING_DATE_PRECISION,
            "tag_schema": tag_schema.SETTING_TAG_SCHEMA,
            "cover_min_side": general.SETTING_COVER_MIN_SIDE,
            "archive_dir": general.SETTING_ARCHIVE_DIR,
            "archive_rules": archive_rules.SETTING_ARCHIVE_RULES,
            "purchases_interval_min": purchases.SETTING_INTERVAL,
            "history_retention_days": history.SETTING_RETENTION,
            "detect_threshold": providers_mod.SETTING_THRESHOLD,
            "detect_margin": providers_mod.SETTING_MARGIN,
            "notification_language": nt.SETTING_LANGUAGE,
            **backup.KEYS,
        }
        for k, v in p.general.items():
            if k not in {"album_fields", "tag_schema"}:
                if k in {"cover_min_side", "purchases_interval_min"}:
                    general.remember_disabled(session, keys[k], v)
                _put(session, keys[k], v)
        # the album fields of an older document (or without the schema's album list) are the schema's album list
        album = p.general.get("album_fields")
        schema = p.general.get("tag_schema")
        if schema is not None and "keep" not in schema:
            schema = {**schema, "keep": tag_schema.get_schema(session)["keep"]}
        if schema is not None and "album" not in schema:
            schema = (
                tag_schema.with_album(schema, album)
                if album is not None
                else tag_schema.keep_album(schema, tag_schema.get_album_fields(session))
            )
        if schema is not None:
            _put(session, tag_schema.SETTING_TAG_SCHEMA, tag_schema.validate_schema(schema))
        elif album is not None:
            _put(session, tag_schema.SETTING_TAG_SCHEMA, tag_schema.with_album(tag_schema.get_schema(session), album))


def import_document(session: Session, doc: Any, mode: Mode, settings: Settings) -> dict[str, Any]:
    p = parse_document(doc, settings)
    try:
        if not p.errors:
            if p.eq_presets is not None:
                eq_presets.begin_write(session)
            validate_against(session, p, mode, settings)
        if p.errors:
            raise ImportInvalid(p.errors)
        pv = preview(session, p, mode, settings)
        apply(session, p, mode)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return pv
