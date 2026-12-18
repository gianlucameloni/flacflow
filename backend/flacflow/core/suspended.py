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
from . import zipimport
from .assisted_workspace import clear_assisted
from .paths import resolve_inside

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


def save(session: Session, ws: Workspace, cfg: Settings, name: str, pending: int, preferences: dict | None = None) -> None:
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
    archives = dict(ws.mounts)
    if ws.source_kind == "zip":
        archives[ws.root_rel] = dict(stage=ws.staging_dir, sha=ws.zip_sha256,
                                     size=ws.zip_size, mtime=ws.zip_mtime_ns)
    zip_bytes = size if ws.source_kind == "zip" else 0
    for item in ws.mounts.values():
        if item.get("stage"):
            amount = sum(p.stat().st_size for p in Path(item["stage"]).rglob("*") if p.is_file())
            size += amount
            if not item.get("cue"):
                zip_bytes += amount
    info = dict(mounts=archives, roots=ws.source_roots or [ws.root_rel], name=name or ws.name,
                saved=utcnow().isoformat(), albums=len(data["album"]), pending=pending,
                size=size, zip_bytes=zip_bytes, preferences=preferences, staging=ws.staging_dir)
    session.add(Suspended(id=ws.id, info=info, payload=payload))
    clear_assisted(session)
    session.flush()
    for table in reversed(TABLES):
        conn.exec_driver_sql(f'DELETE FROM "{table}"')
    session.commit()


def restore(session: Session, saved: Suspended, cfg: Settings) -> None:
    stages: list[Path] = []
    try:
        _restore(session, saved, cfg, stages)
    except Exception:
        for stage in stages:
            zipimport.remove_staging(stage)
        raise


def _restore(session: Session, saved: Suspended, cfg: Settings, stages: list[Path]) -> None:
    data, images, marker = json.loads(zlib.decompress(saved.payload))
    ws = data["workspace"][0]
    if saved.info.get("released"):
        mounts = json.loads(ws.get("mounts", "{}"))
        for rel, item in saved.info["mounts"].items():
            if item.get("cue"):
                continue
            path = checked_archive(cfg, rel, item)
            plan = zipimport.inspect_zip(path, cfg)
            zipimport.check_free_space(cfg, plan)
            stage = zipimport.new_staging_dir(cfg, saved.id)
            stages.append(stage)
            zipimport.extract(path, plan, stage, lambda: False)
            current = checked_archive(cfg, rel, item).stat()
            if ws["source_kind"] == "zip":
                ws.update(staging_dir=str(stage), zip_mtime_ns=current.st_mtime_ns)
            else:
                mounts[rel].update(stage=str(stage), mtime=current.st_mtime_ns)
        ws["mounts"] = json.dumps(mounts)
    if any(not m.get("stage") or not Path(m["stage"]).is_dir() for m in json.loads(ws.get("mounts", "{}")).values()):
        raise ValueError(Msg("workspace.snapshot_error"))
    if ws["staging_dir"] and not Path(ws["staging_dir"]).is_dir():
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


def checked_archive(cfg: Settings, rel: str, item: dict) -> Path:
    from .history import file_sha256

    path = resolve_inside(cfg.source, rel)
    if not path.is_file() or path.stat().st_size != item["size"] or file_sha256(path) != item["sha"]:
        raise ValueError(Msg("zip.changed"))
    return path


def release(session: Session, row: Suspended, cfg: Settings) -> None:
    info = row.info
    if not any(not m.get("cue") for m in info.get("mounts", {}).values()):
        raise ValueError(Msg("workspace.snapshot_error"))
    stages = []
    for rel, item in info["mounts"].items():
        if item.get("cue"):
            continue
        checked_archive(cfg, rel, item)
        stages.append(item["stage"])
    other = info["staging"] if info["staging"] not in stages else None
    size = sum(p.stat().st_size for p in Path(other).rglob("*") if p.is_file()) if other else 0
    size += sum(p.stat().st_size for m in info["mounts"].values() if m.get("cue")
                for p in Path(m["stage"]).rglob("*") if p.is_file())
    row.info = {**info, "staging": other, "released": True, "size": size,
                "saved": utcnow().isoformat(), "restore_bytes": info["size"] - size,
                "mounts": {k: v if v.get("cue") else {**v, "stage": None} for k, v in info["mounts"].items()}}
    session.add(row)
    session.commit()
    for stage in stages:
        zipimport.remove_staging(stage)


def relink(session: Session, row: Suspended, cfg: Settings, old: str, replacement: str) -> None:
    """Change only live source references. Historical exports and user tags stay untouched."""
    from .paths import split_staged_rel, to_rel
    from .workspace import _common_ancestor

    info = row.info
    item = info.get("mounts", {}).get(old)
    new = to_rel(cfg.source, resolve_inside(cfg.source, replacement))
    if (not item or item.get("cue") or not new.lower().endswith(".zip") or split_staged_rel(new)
            or (old != new and reserved(session, new))):
        raise ValueError(Msg("workspace.add_overlap"))
    path = checked_archive(cfg, new, item)
    stat = path.stat()
    updated = {**item, "mtime": stat.st_mtime_ns}
    mounts = dict(info["mounts"])
    del mounts[old]
    mounts[new] = updated
    roots = [new if root == old else root for root in info["roots"]]
    data, images, marker = json.loads(zlib.decompress(row.payload))
    ws = data["workspace"][0]
    ws.update(root_rel=_common_ancestor(roots), source_roots=json.dumps(roots))
    if ws["source_kind"] == "zip":
        ws["zip_mtime_ns"] = stat.st_mtime_ns
    else:
        ws["mounts"] = json.dumps(mounts)
    for table, field in (("track", "rel_path"), ("album", "folder_rel"), ("album", "cover_file")):
        for record in data[table]:
            value = record[field]
            if value and value.startswith(old + "!"):
                record[field] = new + value[len(old):]
    row.payload = zlib.compress(json.dumps([data, images, marker]).encode(), 1)
    row.info = {**info, "roots": roots, "mounts": mounts, "saved": utcnow().isoformat()}
    session.add(row)
    session.commit()
