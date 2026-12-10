"""General settings (DB-backed; the environment only provides the initial defaults)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from sqlmodel import Session

from ..i18n import LocalizedValueError, Msg
from ..settings import Settings
from . import intl_compose
from .export import destinations as dst
from .export import profiles as prof
from .scan import COVER_NAMES, disc_number

SETTING_DISC_REGEX = "disc_regex"
SETTING_COVER_NAMES = "cover_names"
SETTING_ARCHIVE_DIR = "archive_dir"
SETTING_DSD_RATE = "dsd_rate"  # auto | 88.2 | 176.4 (DESIGN 17.2)
SETTING_COVER_MIN_SIDE = "cover_min_side"  # px; 0 = no size check (DESIGN 17.7)
DEFAULT_COVER_MIN_SIDE = 500
SETTING_DISCOGS_TOKEN = "discogs_token"  # write-only (DESIGN 18.10); the environment variable wins
ENV_DISCOGS_TOKEN = "FLACFLOW_DISCOGS_TOKEN"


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


def validate_discogs_token(v: Any) -> str:
    if not isinstance(v, str) or len(v) > 200 or any(c.isspace() or ord(c) < 0x20 for c in v.strip()):
        raise LocalizedValueError(Msg("intl.token_invalid"))
    return v.strip()


def discogs_token(session: Session | None) -> tuple[str, str]:
    """``(token, origin)``: origin is ``env``, ``setting`` or ``none``. The environment value wins."""
    env = os.environ.get(ENV_DISCOGS_TOKEN, "").strip()
    if env:
        return env, "env"
    val = prof.get_setting(session, SETTING_DISCOGS_TOKEN) if session is not None else None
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
        "intl_format": get_intl_format(session),
        "default_intl_format": intl_compose.DEFAULT_FORMAT,
        "discogs_token": discogs_token(session)[1],  # never the value: "env" | "setting" | "none"
        "cover_min_side": get_cover_min_side(session),
        "default_cover_min_side": DEFAULT_COVER_MIN_SIDE,
        "auto_analyze": bool(prof.get_setting(session, "auto_analyze", False)),
        "purchases_interval_min": purchases.get_interval(session),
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
