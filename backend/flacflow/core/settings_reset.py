"""Recreate installation defaults while retaining music, history and folder choices."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from sqlmodel import Session, SQLModel, col, create_engine, select

from ..db.models import AppSetting
from ..i18n import Msg
from ..settings import Settings
from . import backup, general, lastfm, providers, settings_io
from .export import profiles
from .subsonic_devices import Devices

_KEY = secrets.token_bytes(32)
# These options are local to the installation and absent from the portable document.
EXTRA = (
    "itunes_metadata", "itunes_covers", "auto_analyze", general.SETTING_ACCURATERIP_ENABLED,
    general.SETTING_FANART_KEY, general.SETTING_DISCOGS_TOKEN, "folder_check_schedule",
    general.SETTING_ALBUM_FIELDS, general.SETTING_MAX_ENCODERS, general.SETTING_REVIEW_MINUTES,
    general.SETTING_LASTFM_KEY, general.SETTING_LASTFM_SECRET, lastfm.SETTING_ACCOUNT,
    lastfm.SETTING_SUGGESTIONS,
)


def busy(state: Any) -> bool:
    return (
        state.manager.is_loading() or state.automatic.is_active() or state.library.state()["status"] == "running"
        or any(job.is_running() for job in (
            state.exporter, state.cleanup, state.player_copy, state.restructure, state.folder_check,
            state.dest_check, state.analysis, state.integrity, state.lyrics, state.online_fill_job,
            state.compare, state.backups,
        ))
    )


def defaults(settings: Settings) -> dict[str, Any]:
    engine = create_engine("sqlite://")
    try:
        SQLModel.metadata.create_all(engine)
        providers.seed_providers(engine)
        profiles.seed_export(engine, settings)
        with Session(engine) as fresh:
            return settings_io.export_document(fresh, settings)
    finally:
        engine.dispose()


def plan(session: Session, settings: Settings, devices: Devices) -> tuple[settings_io.Parsed, dict[str, Any]]:
    current = settings_io.export_document(session, settings, include_secrets=True)
    parsed = settings_io.parse_document(defaults(settings), settings)
    if parsed.errors or not parsed.exports or not parsed.general:
        raise settings_io.ImportInvalid(parsed.errors)
    # Keep path mappings even when an external drive is offline. Never rebase a destination.
    for key in ("archive_dir", "archive_rules", "history_retention_days", "backup_keep"):
        parsed.general.pop(key, None)
    template = parsed.exports[0]
    existing = current["export_profiles"]
    primary = next((p for p in existing if p["name"] == template["name"]), existing[0])
    restored = []
    for old in [primary, *(p for p in existing if p is not primary)]:
        row = deepcopy(template)
        if old is not primary:
            if all(old[d]["base_path"] == primary[d]["base_path"] for d in profiles.DESTINATIONS):
                continue
            row["name"] = old["name"]
        for dest in profiles.DESTINATIONS:
            row[dest]["base_path"] = old[dest]["base_path"]
        restored.append(row)
    parsed.exports = restored
    preview = settings_io.preview(session, parsed, "replace", settings)
    local = {row.key: row.value for row in session.exec(select(AppSetting).where(col(AppSetting.key).in_(EXTRA)))}
    subsonic = devices.read()
    fingerprint = json.dumps([current, local, subsonic.public(), preview], sort_keys=True).encode()
    return parsed, {
        **preview, "valid": True, "errors": [],
        "token": hmac.new(_KEY, fingerprint, hashlib.sha256).hexdigest(),
        "devices": [d.name for d in subsonic.devices],
        "automatic": [p["name"] for p in current["providers"] if p["auto"].get("enabled") or p["auto"].get("assisted")],
        "paths": sorted({row[d]["base_path"] for row in restored for d in profiles.DESTINATIONS if row[d]["base_path"]}),
    }


def snapshot(settings: Settings, devices: Devices) -> Path:
    folder = settings.config / "reset-backups"
    if folder.is_symlink():
        raise backup.BackupError(Msg("launcher.snapshot_link"))
    folder.mkdir(mode=0o700, exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=folder))
    db = target / "flacflow.db"
    db.touch(mode=0o600, exist_ok=False)
    backup._copy_database(settings.db_path, db)
    if devices.path.exists():
        copy = target / devices.path.name
        copy.touch(mode=0o600, exist_ok=False)
        copy.write_bytes(devices.path.read_bytes())
    return target.rename(folder / target.name.replace(".incomplete-", "before-reset-"))


def apply(session: Session, parsed: settings_io.Parsed) -> None:
    settings_io.apply(session, parsed, "replace")
    for key in EXTRA:
        row = session.get(AppSetting, key)
        if row is not None:
            session.delete(row)
    session.flush()
