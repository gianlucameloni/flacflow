"""General settings (DB-backed; the environment only provides the initial defaults)."""

from __future__ import annotations

import re
from typing import Any

from sqlmodel import Session

from ..settings import Settings
from .export import profiles as prof
from .paths import UnsafePathError, resolve_inside
from .scan import COVER_NAMES, disc_number

SETTING_DISC_REGEX = "disc_regex"
SETTING_COVER_NAMES = "cover_names"


def validate_disc_regex(rx: str) -> str:
    if not isinstance(rx, str) or not rx.strip():
        raise ValueError("regex vuota")
    try:
        compiled = re.compile(rx, re.IGNORECASE)
    except re.error as exc:
        raise ValueError(f"regex non valida: {exc}") from exc
    if "disc" not in compiled.groupindex:
        raise ValueError("la regex deve contenere un gruppo con nome «disc», es. (?P<disc>\\d+)")
    return rx


def validate_cover_names(names: Any) -> list[str]:
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("i nomi delle copertine devono essere una lista di testi")
    out: list[str] = []
    for n in names:
        n = n.strip().casefold()
        if not n:
            continue
        if any(c in n for c in "/\\\x00") or "." in n:
            raise ValueError(f"nome non valido «{n}»: indicare solo il nome senza estensione")
        if n not in out:
            out.append(n)
    if not out:
        raise ValueError("indicare almeno un nome di copertina")
    return out


def validate_processed_dir(settings: Settings, value: str) -> str:
    rel = str(value).strip().strip("/")
    if not rel:
        raise ValueError("cartella Processati vuota")
    try:
        resolve_inside(settings.source, rel)
    except (ValueError, UnsafePathError) as exc:
        raise ValueError(f"cartella Processati non valida: {exc}") from exc
    return rel


def get_disc_regex(session: Session, settings: Settings) -> str:
    val = prof.get_setting(session, SETTING_DISC_REGEX)
    return val if isinstance(val, str) and val else settings.disc_regex


def get_cover_names(session: Session) -> list[str]:
    val = prof.get_setting(session, SETTING_COVER_NAMES)
    return list(val) if isinstance(val, list) and val else list(COVER_NAMES)


def view(session: Session, settings: Settings) -> dict[str, Any]:
    return {
        "disc_regex": get_disc_regex(session, settings),
        "default_disc_regex": settings.disc_regex,
        "cover_names": get_cover_names(session),
        "default_cover_names": list(COVER_NAMES),
        "processed_dir": prof.get_processed_dir(session),
        "default_processed_dir": prof.DEFAULT_PROCESSED_DIR,
        "auto_analyze": bool(prof.get_setting(session, "auto_analyze", False)),
        "source_name": settings.source.name or "source",
    }


def test_disc_regex(rx: str, names: list[str]) -> list[dict[str, Any]]:
    compiled = re.compile(validate_disc_regex(rx), re.IGNORECASE)
    return [{"name": n, "disc": disc_number(n, compiled)} for n in names]
