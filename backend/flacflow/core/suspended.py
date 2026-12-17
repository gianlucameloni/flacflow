"""Transactional snapshots of the single active workspace including undo and redo."""
import base64
import hashlib
import json
import zlib
from pathlib import Path

from sqlmodel import Session, select

from ..db.models import AppSetting, Provider, Suspended, Workspace, utcnow
from ..i18n import Msg
from ..settings import Settings
from .assisted_workspace import clear_assisted

# Parent tables first. Retain the SQLite representation of timestamps, JSON and messages.
TABLES = ("workspace", "album", "picture", "track", "changeset", "change", "exportrun",
          "exportitem", "findingdismissal", "albumrelease", "replaygaincache")


def reserved(session: Session, path: str) -> bool:
    target = Path(path.casefold())
    for info in session.exec(select(Suspended.info)):
        for root in info["roots"]:
            other = Path(root.casefold())
            if target.is_relative_to(other) or other.is_relative_to(target):
                return True
    return False


def save(session: Session, ws: Workspace, cfg: Settings, name: str, pending: int) -> None:
    conn = session.connection()
    data = {table: [dict(row) for row in conn.exec_driver_sql(f'SELECT * FROM "{table}"').mappings()]
            for table in TABLES}
    marker = session.get(AppSetting, "assisted_workspace")
    images = {}
    for pic in data["picture"]:
        key = f"{pic['hash']}.{pic['ext']}"
        raw = (cfg.pictures_dir / key).read_bytes()
        if hashlib.sha256(raw).hexdigest() != pic["hash"]:
            raise ValueError(Msg("workspace.snapshot_error"))
        images[key] = base64.b64encode(raw).decode()
    payload = zlib.compress(json.dumps([data, images, marker.value if marker else None]).encode(), 1)
    size = 0
    if ws.staging_dir:
        size = sum(p.stat().st_size for p in Path(ws.staging_dir).rglob("*") if p.is_file())
    info = dict(roots=ws.source_roots or [ws.root_rel], name=name or ws.name,
                saved=utcnow().isoformat(), albums=len(data["album"]), pending=pending,
                size=size, staging=ws.staging_dir)
    session.add(Suspended(id=ws.id, info=info, payload=payload))
    clear_assisted(session)
    session.flush()
    for table in reversed(TABLES):
        conn.exec_driver_sql(f'DELETE FROM "{table}"')
    session.commit()


def restore(session: Session, saved: Suspended, cfg: Settings) -> None:
    data, images, marker = json.loads(zlib.decompress(saved.payload))
    if saved.info["staging"] and not Path(saved.info["staging"]).is_dir():
        raise ValueError(Msg("workspace.snapshot_error"))
    for key, encoded in images.items():
        raw = base64.b64decode(encoded)
        if Path(key).name != key or hashlib.sha256(raw).hexdigest() != key.split(".")[0]:
            raise ValueError(Msg("workspace.snapshot_error"))
        (cfg.pictures_dir / key).write_bytes(raw)
    providers = set(session.exec(select(Provider.id)))
    for album in data["album"]:
        if album["provider_id"] not in providers:
            album["provider_id"] = None
    data["workspace"][0]["name"] = saved.info["name"]
    conn = session.connection()
    for table in TABLES:
        if rows := data[table]:
            keys = list(rows[0])
            if not all(key.isidentifier() for key in keys):
                raise ValueError(Msg("workspace.snapshot_error"))
            columns = ",".join(f'"{key}"' for key in keys)
            params = ",".join("?" for _ in keys)
            conn.exec_driver_sql(f'INSERT INTO "{table}" ({columns}) VALUES ({params})',
                                 [tuple(row[k] for k in keys) for row in rows])
    if marker:
        session.add(AppSetting(key="assisted_workspace", value=marker))
    session.delete(saved)
    session.commit()
