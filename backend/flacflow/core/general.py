"""General settings (DB-backed; the environment only provides the initial defaults)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal, cast

from sqlmodel import Session

from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from . import editions, fanart, intl_compose, intl_import, markets, tag_formats, tag_schema
from .export import destinations as dst
from .export import profiles as prof
from .online import DEFAULT_DURATION_PERCENT
from .scan import COVER_NAMES, disc_number

SETTING_EDITION_SUFFIXES = "edition_suffixes"


def validate_suffixes(values: Any) -> list[str]:
    def valid(value):
        return (isinstance(value, str) and 0 < len(value.strip()) <= 80 and value.isprintable()
                and not value.strip().isnumeric() and not any(ch in value for ch in "()[]"))

    if not isinstance(values, list) or len(values) > 100 or not all(map(valid, values)):
        raise LocalizedValueError(Msg("general.edition_suffix_invalid"))
    unique = {}
    for value in values:
        unique.setdefault(editions.label_key(value), value.strip())
    return list(unique.values())


def edition_suffixes(session: Session) -> tuple[str, ...]:
    return tuple(prof.get_setting(session, SETTING_EDITION_SUFFIXES, []))


SETTING_MAX_ENCODERS = "max_encoders"
MAX_AUDIO_WORKERS = 32
SETTING_REVIEW_MINUTES = "review_retention_minutes"
DEFAULT_REVIEW_MINUTES = 1440


def review_minutes(session: Session) -> int:
    value = prof.get_setting(session, SETTING_REVIEW_MINUTES)
    return value if type(value) is int and 15 <= value <= 10080 else DEFAULT_REVIEW_MINUTES


SETTING_ACCURATERIP_ENABLED = "accuraterip_enabled"
SETTING_DISC_REGEX = "disc_regex"
SETTING_COVER_NAMES = "cover_names"
SETTING_ARCHIVE_DIR = "archive_dir"
SETTING_DSD_RATE = "dsd_rate"  # auto | 88.2 | 176.4 (DESIGN 17.2)
SETTING_COVER_MIN_SIDE = "cover_min_side"  # px; 0 = no size check (DESIGN 17.7)
DEFAULT_COVER_MIN_SIDE = 500
SETTING_FANART_KEY = "fanart_api_key"
SETTING_DISCOGS_TOKEN = "discogs_token"  # write-only (DESIGN 18.10); the environment variable wins
SETTING_LASTFM_KEY = "lastfm_api_key"  # write-only; the environment variables win
SETTING_LASTFM_SECRET = "lastfm_secret"
ENV_LASTFM_KEY = "FLACFLOW_LASTFM_API_KEY"
ENV_LASTFM_SECRET = "FLACFLOW_LASTFM_SECRET"
SETTING_DURATION_PERCENT = "edition_duration_percent"
SETTING_INTL_PREFERENCE = "intl_preference"
IntlPreference = Literal["automatic", "prefer_official", "prefer_transliteration"]
INTL_PREFERENCES = ("automatic", "prefer_official", "prefer_transliteration")
ENV_DISCOGS_TOKEN = "FLACFLOW_DISCOGS_TOKEN"
SETTING_ALBUM_FIELDS = tag_schema.SETTING_ALBUM_FIELDS  # legacy; the album fields are the schema's album list (18.12)
DEFAULT_ALBUM_FIELDS = tag_schema.DEFAULT_ALBUM


def saved_encoders(session: Session) -> int:
    value = prof.get_setting(session, SETTING_MAX_ENCODERS)
    return value if type(value) is int and 1 <= value <= MAX_AUDIO_WORKERS else 2


def validate_disc_regex(rx: str) -> str:
    if not isinstance(rx, str) or not rx.strip():
        raise LocalizedValueError(Msg("general.regex_empty"))
    try:
        compiled = re.compile(rx, re.IGNORECASE)
    except re.error as exc:
        raise LocalizedValueError(Msg("rule.regex_invalid", error=str(exc))) from exc
    if "disc" not in compiled.groupindex:
        raise LocalizedValueError(Msg("general.disc_group"))
    return rx


def validate_cover_names(names: Any) -> list[str]:
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise LocalizedValueError(Msg("general.cover_names_list"))
    out: list[str] = []
    for n in names:
        n = n.strip().casefold()
        if not n:
            continue
        if any(c in n for c in "/\\\x00") or "." in n:
            raise LocalizedValueError(Msg("general.cover_name_invalid", name=n))
        if n not in out:
            out.append(n)
    if not out:
        raise LocalizedValueError(Msg("general.cover_name_required"))
    return out


def validate_album_fields(v: Any) -> list[str]:
    """An ordered list of tag names (Vorbis comment rules, like every tag name), without duplicates (case-insensitive)."""
    from .overlay import OverlayError, validate_key

    if not isinstance(v, list) or not all(isinstance(k, str) for k in v):
        raise LocalizedValueError(Msg("general.album_fields_list"))
    out: list[str] = []
    for raw in v:
        key = raw.strip()
        if not key:
            continue
        try:
            validate_key(key)
        except OverlayError as exc:
            raise LocalizedValueError(Msg("general.album_field_invalid", name=key)) from exc
        key = key.upper()
        if key not in out:
            out.append(key)
    return out


def get_album_fields(session: Session) -> list[str]:
    """The album-wide tags of the tag schema (an empty list is a choice: the panel shows no album field)."""
    return tag_schema.get_album_fields(session)


def get_disc_regex(session: Session, settings: Settings) -> str:
    val = prof.get_setting(session, SETTING_DISC_REGEX)
    return val if isinstance(val, str) and val else settings.disc_regex


def get_cover_names(session: Session) -> list[str]:
    val = prof.get_setting(session, SETTING_COVER_NAMES)
    return list(val) if isinstance(val, list) and val else list(COVER_NAMES)


def validate_dsd_rate(v: Any) -> str:
    from .convert import DSD_RATES

    if not isinstance(v, str) or v not in DSD_RATES:
        raise LocalizedValueError(Msg("general.dsd_rate_invalid"))
    return v


def get_dsd_rate(session: Session) -> str:
    val = prof.get_setting(session, SETTING_DSD_RATE)
    return val if isinstance(val, str) and val in ("auto", "88.2", "176.4") else "auto"


def validate_cover_min_side(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10000:
        raise LocalizedValueError(Msg("general.cover_min_side_invalid"))
    return v


def get_cover_min_side(session: Session) -> int:
    val = prof.get_setting(session, SETTING_COVER_MIN_SIDE)
    return val if isinstance(val, int) and not isinstance(val, bool) and 0 <= val <= 10000 else DEFAULT_COVER_MIN_SIDE


def get_intl_format(session: Session) -> str:
    return prof.get_intl_format(session)


def validate_duration_percent(value: object) -> float:
    if type(value) not in (int, float) or not 0 <= value <= 100:
        raise LocalizedValueError(Msg("intl.duration_percent_invalid"))
    return float(value)


def edition_markets(session: Session) -> markets.Config:
    return markets.validate(prof.get_setting(session, markets.KEY, {}))


def duration_percent(session: Session) -> float:
    value = prof.get_setting(session, SETTING_DURATION_PERCENT, DEFAULT_DURATION_PERCENT)
    try:
        return validate_duration_percent(value)
    except ValueError:
        return DEFAULT_DURATION_PERCENT


def validate_intl_preference(value: object) -> IntlPreference:
    if value not in INTL_PREFERENCES:
        raise LocalizedValueError(Msg("intl.preference_invalid"))
    return cast(IntlPreference, value)


def get_intl_preference(session: Session) -> IntlPreference:
    value = prof.get_setting(session, SETTING_INTL_PREFERENCE)
    return cast(IntlPreference, value) if value in INTL_PREFERENCES else "automatic"


def validate_discogs_token(v: Any) -> str:
    if not isinstance(v, str) or len(v) > 200 or any(c.isspace() or ord(c) < 0x20 for c in v.strip()):
        raise LocalizedValueError(Msg("intl.token_invalid"))
    return v.strip()


def discogs_token(session: Session | None) -> tuple[str, str]:
    return _credential(session, ENV_DISCOGS_TOKEN, SETTING_DISCOGS_TOKEN)


def fanart_key(session: Session | None) -> tuple[str, str]:
    return _credential(session, fanart.ENV, SETTING_FANART_KEY)


def validate_lastfm(v: str) -> str:
    v = v.strip()
    if v and (len(v) > 100 or not v.isascii() or not v.isalnum()):
        raise LocalizedValueError(Msg("lastfm.invalid"))
    return v


def lastfm_credentials(session: Session | None) -> tuple[tuple[str, str], tuple[str, str]]:
    """The API key and the shared secret of the installation's own Last.fm application."""
    return (_credential(session, ENV_LASTFM_KEY, SETTING_LASTFM_KEY),
            _credential(session, ENV_LASTFM_SECRET, SETTING_LASTFM_SECRET))


def _credential(session: Session | None, variable: str, setting: str) -> tuple[str, str]:
    """``(token, origin)``: origin is ``env``, ``setting`` or ``none``. The environment value wins."""
    env = os.environ.get(variable, "").strip()
    if env:
        return env, "env"
    val = prof.get_setting(session, setting) if session is not None else None
    if isinstance(val, str) and val.strip():
        return val.strip(), "setting"
    return "", "none"


def get_archive_dir(session: Session, settings: Settings | None = None) -> str:
    """The archive folder. Never chosen (no value stored) and exactly one archive root configured: that root is
    the default, so the archive works without visiting Settings. An explicit empty value (Clear) stays empty."""
    val = prof.get_setting(session, SETTING_ARCHIVE_DIR)
    if isinstance(val, str):
        return val
    roots = settings.archive_root_paths if settings is not None else []
    return str(roots[0]) if len(roots) == 1 else ""


def validate_archive_dir(
    session: Session, settings: Settings, raw: str, ws_dir: Path | None = None
) -> tuple[Path | None, Msg | None]:
    """``(resolved, None)`` / ``(None, error)``; empty input -> ``(None, None)`` (not configured)."""
    if not isinstance(raw, str):
        return None, Msg("general.archive_text")
    return dst.validate_archive_dir(settings, dst.archive_guard(settings, session, ws_dir), raw)


def itunes_metadata(session: Session) -> bool:
    return prof.get_setting(session, "itunes_metadata", False) is True


def itunes_covers(session: Session) -> bool:
    return prof.get_setting(session, "itunes_covers", False) is True


def accuraterip_enabled(session: Session) -> bool:
    return prof.get_setting(session, SETTING_ACCURATERIP_ENABLED, False) is True


def remember_disabled(session: Session, key: str, value: int) -> None:
    """Keep the last enabled value on this installation, outside the settings file."""
    if value == 0:
        previous = prof.get_setting(session, key)
        if type(previous) is int and previous > 0:
            prof.store_setting(session, f"last_{key}", previous)


def view(session: Session, settings: Settings, ws_dir: Path | None = None) -> dict[str, Any]:
    from . import (  # (purchases imports this module)
        archive_rules,
        backup,
        history,
        notifications,
        providers,
        purchases,
    )

    archive_dir = get_archive_dir(session, settings)
    _resolved, archive_error = validate_archive_dir(session, settings, archive_dir, ws_dir)
    return {
        "archive_dir": archive_dir,
        "archive_error": archive_error,  # a stored folder that no longer validates (env changed)
        "archive_roots": [r.view() for r in dst.check_roots(settings, kind="archive")],
        "archive_rules": archive_rules.rule_views(session, settings, ws_dir),
        "disc_regex": get_disc_regex(session, settings),
        "default_disc_regex": settings.disc_regex,
        "cover_names": get_cover_names(session),
        "default_cover_names": list(COVER_NAMES),
        "dsd_rate": get_dsd_rate(session),
        "album_fields": get_album_fields(session),
        "date_precision": tag_formats.get_date_precision(session),
        "default_date_precision": tag_formats.DEFAULT_PRECISION,
        "default_album_fields": list(DEFAULT_ALBUM_FIELDS),
        "tag_schema": tag_schema.get_schema(session),
        "default_tag_schema": tag_schema.default_schema(),
        "keep_groups": tag_schema.KEEP_GROUPS,
        "managed_tags": list(tag_schema.MANAGED_TAGS),
        "intl_format": get_intl_format(session),
        "intl_import_mode": intl_import.get_mode(session),
        "default_intl_format": intl_compose.DEFAULT_FORMAT,
        "edition_markets": edition_markets(session),
        "edition_countries": markets.COUNTRIES,
        "edition_duration_percent": duration_percent(session),
        "edition_suffixes": list(edition_suffixes(session)),
        "intl_preference": get_intl_preference(session),
        "fanart_api_key": fanart_key(session)[1],
        "discogs_token": discogs_token(session)[1],  # never the value: "env" | "setting" | "none"
        "max_encoders": saved_encoders(session),
        "review_retention_minutes": review_minutes(session),
        "active_encoders": settings.max_encoders,
        "encoders_managed": "max_encoders" in settings.model_fields_set,
        "audio_cpus": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1,
        "cover_min_side": get_cover_min_side(session),
        "last_cover_min_side": prof.get_setting(session, f"last_{SETTING_COVER_MIN_SIDE}"),
        "default_cover_min_side": DEFAULT_COVER_MIN_SIDE,
        "itunes_metadata": itunes_metadata(session),
        "itunes_covers": itunes_covers(session),
        "accuraterip_enabled": accuraterip_enabled(session),
        "auto_analyze": bool(prof.get_setting(session, "auto_analyze", False)),
        "purchases_interval_min": purchases.get_interval(session),
        "last_purchases_interval_min": prof.get_setting(session, f"last_{purchases.SETTING_INTERVAL}"),
        "default_purchases_interval_min": purchases.DEFAULT_INTERVAL_MIN,
        "history_retention_days": history.get_retention_days(session),
        **backup.get_config(session),
        "default_history_retention_days": history.DEFAULT_RETENTION_DAYS,
        "detect_threshold": providers.get_detect_params(session)[0],
        "detect_margin": providers.get_detect_params(session)[1],
        "default_detect_threshold": providers.DEFAULT_THRESHOLD,
        "default_detect_margin": providers.DEFAULT_MARGIN,
        "notification_language": notifications.get_language(session),
        "source_name": settings.source.name or "source",
    }


def test_disc_regex(rx: str, names: list[str]) -> list[dict[str, Any]]:
    compiled = re.compile(validate_disc_regex(rx), re.IGNORECASE)
    return [{"name": n, "disc": disc_number(n, compiled)} for n in names]
