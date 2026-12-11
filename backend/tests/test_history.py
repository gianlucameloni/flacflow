"""Phase 7b / 15: export history (information only), simplified cleanup."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import sqlalchemy as sa
from conftest import hash_tree
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from sqlmodel import Session, select
from test_cleanup import album_id, do_cleanup, open_ws
from test_export import plan, run_export, std_profile
from test_integrity import corrupt_library

from flacflow.core import settings_io, spectrogram
from flacflow.core.export import runner
from flacflow.db.models import HistoryFile, HistoryRun


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def set_date(client: TestClient, name: str, date: str) -> None:
    aid = album_id(client, name)
    ids = [t["id"] for t in client.get(f"/api/albums/{aid}/tracks").json()["tracks"]]
    r = client.patch(
        "/api/tracks/tags", json={"track_ids": ids, "ops": [{"op": "set", "key": "DATE", "values": [date]}]}
    )
    assert r.status_code == 200, r.text


def export_blue(client: TestClient, dests=("flac", "mp3"), profile=None, **extra) -> tuple[dict, dict]:
    pl = plan(client, dests, [album_id(client, "Blue")], profile=profile)
    assert pl["ok"], pl
    return pl, run_export(client, pl, **extra)


def cover_profile(client: TestClient) -> dict:
    p = std_profile(client)
    return client.post("/api/export-profiles", json={
        **p, "name": "Cover", "flac": {**p["flac"], "cover_jpg": True}, "mp3": {**p["mp3"], "cover_jpg": True},
    }).json()


def hist_rows(client: TestClient) -> list[HistoryFile]:
    with Session(client.app.state.engine) as s:
        return list(s.exec(select(HistoryFile).order_by(HistoryFile.id)).all())


# ------------------------------------------------------------------ recording


def test_history_records_verified_files_with_sha256(client, library, settings):
    open_ws(client)
    pl, run = export_blue(client)
    assert run["totals"]["verified"] == pl["item_count"] + len(pl["covers"]) - run["totals"]["skipped"]
    rows = hist_rows(client)
    assert rows and all(r.status == "verified" for r in rows)
    flac = next(r for r in rows if r.destination == "flac" and r.kind == "track")
    f = settings.export_flac / flac.dest_path
    assert flac.sha256 == sha(f) and flac.size == f.stat().st_size and flac.mtime_ns == f.stat().st_mtime_ns
    assert flac.src_rel == "Acquisti/Nested/Rina/Blue/01 a.flac"
    assert flac.src_md5 and flac.src_md5 == f"{FLAC(f).info.md5_signature:032x}"
    assert flac.album_folder_rel == "Acquisti/Nested/Rina/Blue" and flac.album_title == "Blue"
    assert flac.album_artist == "Rina"
    mp3 = next(r for r in rows if r.destination == "mp3" and r.kind == "track")
    assert mp3.sha256 == sha(settings.export_mp3 / mp3.dest_path)
    covers = [r for r in rows if r.kind == "cover"]
    for c in covers:
        root = settings.export_flac if c.destination == "flac" else settings.export_mp3
        assert c.sha256 == sha(root / c.dest_path) and c.src_rel == ""


def test_history_survives_cleanup_and_workspace_close(client, library, settings):
    open_ws(client)
    _, run = export_blue(client, ("flac",))
    n = len(hist_rows(client))
    assert n
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert do_cleanup(client, run, "delete", pv["file_count"]).status_code == 200
    client.delete("/api/workspace")
    assert client.get("/api/workspace").json()["status"] == "empty"
    assert len(hist_rows(client)) == n
    runs = client.get("/api/export-history").json()["runs"]
    assert len(runs) == 1 and runs[0]["workspace_rel"] == "Acquisti" and runs[0]["counts"]["flac"]["files"] == n


def test_unverified_files_are_not_recorded(client, library, monkeypatch):
    open_ws(client)
    monkeypatch.setattr(runner, "verify_flac", lambda *a, **k: (False, "boom"))
    pl, run = export_blue(client, ("flac",))
    assert run["totals"]["verify_failed"] >= 1
    rows = hist_rows(client)
    assert all(r.kind == "cover" for r in rows)  # tracks failed verification: not recorded
    assert not [r for r in rows if r.kind == "track"]


def test_verify_disabled_records_written(client, library):
    open_ws(client)
    p = std_profile(client)
    off = client.post("/api/export-profiles", json={
        **p, "name": "NoVerify", "flac": {**p["flac"], "verify": False}, "mp3": {**p["mp3"], "verify": False},
    }).json()
    export_blue(client, ("flac",), profile=off)
    rows = [r for r in hist_rows(client) if r.kind == "track"]
    assert rows and all(r.status == "written" and len(r.sha256) == 64 for r in rows)


def test_skipped_files_are_not_recorded(client, library):
    open_ws(client)
    export_blue(client, ("flac",))
    n = len(hist_rows(client))
    export_blue(client, ("flac",), conflict="skip")
    assert len(hist_rows(client)) == n  # nothing written -> nothing recorded; no empty run either
    assert len(client.get("/api/export-history").json()["runs"]) == 1


def test_overwrite_supersedes_previous_row_of_same_path(client, library):
    open_ws(client)
    export_blue(client, ("flac",))
    export_blue(client, ("flac",), conflict="overwrite")
    rows = [r for r in hist_rows(client) if r.kind == "track"]
    assert len(rows) == 2 and rows[0].removed_at is not None and rows[1].removed_at is None


# ------------------------------------------------------------------ history API


def test_history_list_files_and_forget(client, library, settings):
    open_ws(client)
    export_blue(client)
    export_blue(client, ("flac",), conflict="overwrite")
    runs = client.get("/api/export-history").json()["runs"]
    assert len(runs) == 2
    first = runs[-1]
    assert first["profile_name"] == "Standard" and set(first["counts"]) == {"flac", "mp3"}
    assert first["counts"]["flac"]["removed"] >= 1  # superseded by the second run
    files = client.get(f"/api/export-history/{first['id']}/files").json()
    assert files["total"] == len(files["files"]) and files["files"][0]["sha256"]
    assert client.get("/api/export-history/999/files").status_code == 404
    tree = hash_tree(settings.export_flac), hash_tree(settings.export_mp3)
    assert client.delete(f"/api/export-history/{first['id']}").status_code == 200
    assert client.delete(f"/api/export-history/{first['id']}").status_code == 404
    assert len(client.get("/api/export-history").json()["runs"]) == 1
    assert client.delete("/api/export-history").status_code == 200
    assert client.get("/api/export-history").json()["runs"] == [] and hist_rows(client) == []
    assert (hash_tree(settings.export_flac), hash_tree(settings.export_mp3)) == tree  # files untouched


# ------------------------------------------------------------------ cleanup


def test_cleanup_modes_keep_and_delete_only(client, library, settings):
    open_ws(client)
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    run = run_export(client, pl)
    assert do_cleanup(client, run, "move").status_code == 422
    assert client.get("/api/settings/general").json().get("processed_dir") is None
    assert do_cleanup(client, run, "keep").status_code == 200


def test_forced_album_is_keep_only(client, library, settings):
    t = corrupt_library(client, library)
    p = std_profile(client)
    pl = client.post("/api/export/plan", json={"profile_id": p["id"], "destinations": ["flac"],
                                                "force_tracks": [t["id"]]}).json()
    run = run_export(client, pl, force_tracks=[t["id"]])
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert [a["album_id"] for a in pv["forced_albums"]] == [a["album_id"] for a in pv["forced_albums"]] and pv["forced_albums"]
    forced_id = pv["forced_albums"][0]["album_id"]
    assert forced_id not in pv["album_ids"]
    assert all(forced_id != a for a in pv["album_ids"])
    before = (settings.source / "Acquisti/Nested/Rina/Blue/01 a.flac").read_bytes()
    r = do_cleanup(client, run, "delete", pv["file_count"])
    assert (settings.source / "Acquisti/Nested/Rina/Blue/01 a.flac").read_bytes() == before
    assert (settings.source / "Acquisti/Nested/Rina/Blue").is_dir()
    assert r.status_code in (200, 400)
    names = [a["name"] for a in client.get("/api/albums").json()]
    assert "Blue" in names  # not forgotten by a delete
    assert do_cleanup(client, run, "keep").status_code == 200
    assert client.get("/api/workspace").json()["status"] == "empty"  # Blue was the only one left


# ------------------------------------------------------------------ settings import


def test_settings_import_processed_dir_is_ignored_with_warning(client):
    doc = client.get("/api/settings/file").json()
    assert "processed_dir" not in doc["general"]
    doc["general"]["processed_dir"] = "Fatti"
    pv = client.post("/api/settings/file/preview", json={"document": doc, "mode": "replace"}).json()
    assert pv["valid"] and any("Processati" in w for w in pv["warnings"])
    assert all(c["key"] != "processed_dir" for c in pv["sections"].get("general", {}).get("changes", []))
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200 and r.json()["warnings"]
    assert "processed_dir" not in client.get("/api/settings/general").json()
    doc2 = client.get("/api/settings/file").json()
    doc2["processed_dir"] = "x"  # top-level: ignored as well
    pv2 = client.post("/api/settings/file/preview", json={"document": doc2, "mode": "merge"}).json()
    assert pv2["valid"] and pv2["warnings"]
    clean = client.get("/api/settings/file").json()
    assert client.post("/api/settings/file/preview", json={"document": clean}).json()["warnings"] == []
    _ = settings_io


# ------------------------------------------------------------------ migration


def test_migration_0009_drops_processed_setting_and_keeps_data(tmp_path):
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0008")
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('processed_dir', '\"_p\"')"))
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('disc_regex', '\"x\"')"))
    run_migrations(engine)
    with engine.connect() as conn:
        keys = {r[0] for r in conn.execute(sa.text("SELECT key FROM appsetting"))}
        assert keys == {"disc_regex", "tag_schema"}  # (0029 stores the tag schema)
        assert conn.execute(sa.text("SELECT count(*) FROM historyrun")).scalar() == 0
        cols = {r[1] for r in conn.execute(sa.text("PRAGMA table_info(exportrun)"))}
        assert "previous_report" not in cols  # dropped by 0018 (DESIGN 14.2)
    with Session(engine) as s:
        assert s.exec(select(HistoryRun)).all() == []


# ------------------------------------------------------------------ spectrogram cache cap


def test_spectrogram_cache_is_pruned_oldest_first(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    now = time.time()
    for i in range(5):
        f = cache / f"k{i}-1000x500.png"
        f.write_bytes(b"x" * 1000)
        os.utime(f, (now - 100 + i, now - 100 + i))
    # k0 was just used: it becomes the freshest
    os.utime(cache / "k0-1000x500.png", (now, now - 100))
    keep = cache / "k4-1000x500.png"
    removed = spectrogram.prune_cache(cache, max_bytes=3000, keep=keep)
    left = sorted(p.name for p in cache.iterdir())
    assert removed == 2 and left == ["k0-1000x500.png", "k3-1000x500.png", "k4-1000x500.png"]
    (cache / ".tmp-in-flight.png").write_bytes(b"y" * 10_000)
    assert spectrogram.prune_cache(cache, max_bytes=0, keep=keep) == 2  # temp files are never touched
    assert (cache / ".tmp-in-flight.png").exists() and keep.exists()
