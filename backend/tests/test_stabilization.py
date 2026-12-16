"""Regression cases for interrupted migrations and late workspace requests."""

import json
import sys
import threading

import pytest
from alembic import command
from sqlmodel import Session
from test_export import open_ws

from flacflow.core import folder_check, replaygain
from flacflow.core.hooks import script_usable
from flacflow.core.procgate import ProcessGate
from flacflow.db.models import Album, Track, Workspace
from flacflow.db.session import alembic_config, make_engine, run_migrations


def test_ddl_rolls_back_and_retries_with_a_populated_workspace(tmp_path, monkeypatch):
    engine = make_engine(tmp_path / "populated.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0041")
        conn.exec_driver_sql(
            "INSERT INTO workspace (id,root_rel,name,status,warnings,created_at,track_count,album_count,"
            "undo_cursor,source_kind,automatic) VALUES (9,'a','a','loaded','[]','2026-01-01',1,1,0,'folder',0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO album (id,workspace_id,folder_rel,position) VALUES (3,9,'a',0)"
        )
    with Session(engine) as session:
        session.add(Track(id=7, workspace_id=9, album_id=3, rel_path="a/1.flac", size=8, mtime_ns=42))
        session.commit()

    real_upgrade = command.upgrade

    def interrupt(config, revision):
        real_upgrade(config, "0042")
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(command, "upgrade", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            run_migrations(engine)
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0041"
        assert not conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE name='librarysharedplaylist'").all()
    run_migrations(engine)
    with Session(engine) as session:
        assert session.get(Track, 7).album_id == 3
        assert session.get(Album, 3).workspace_id == 9
        assert session.get(Album, 3).liner_notes is None
        assert session.get(Workspace, 9).name == "a"
    with engine.connect() as conn:
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()
        for table in ("album", "track"):
            sql = conn.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name=?", (table,)).scalar_one()
            assert "AUTOINCREMENT" in sql.upper()


def test_stale_edit_after_reopening_rejected_even_for_legacy_clients(client, library):
    open_ws(client)
    ws = client.get("/api/workspace").json()
    album = client.get("/api/albums").json()[0]["id"]
    tid = client.get(f"/api/albums/{album}/tracks").json()["tracks"][0]["id"]
    assert client.delete("/api/workspace").status_code == 204
    open_ws(client)
    item = {"track_id": tid, "ops": [{"op": "set", "key": "TITLE", "values": ["stale"]}]}
    assert client.post("/api/tracks/edit", json={"items": [item], "workspace_id": ws["id"]}).status_code == 409
    assert client.post("/api/tracks/edit", json={"items": [item]}).status_code >= 400
    assert not client.get("/api/history").json()["items"]


@pytest.mark.parametrize("output", ["", "nothing\n"])
def test_replaygain_extracts_stderr_even_with_empty_stdout(output):
    cmd = [sys.executable, "-c", f"import sys; sys.stdout.write({output!r}); sys.exit('decode failed')"]
    with pytest.raises(replaygain.MeasureError):
        replaygain.run_ffmpeg(cmd, None, None)


def test_manifest_cannot_follow_external_symlinks(tmp_path):
    root = tmp_path / "album"
    root.mkdir()
    outside = tmp_path / "elsewhere"
    outside.write_bytes(b"fixture")
    (root / "reference").symlink_to(outside)
    (root / folder_check.MANIFEST_NAME).write_text(json.dumps({"files": [{"path": "reference", "size": 7}]}))
    report = folder_check.check_manifest(root, threading.Event())
    assert report["checked"] == 0
    assert report["mismatched"][0]["reason"].code == "fcheck.manifest_bad_path"


def test_cancel_before_acquiring_slot():
    gate = ProcessGate(1)
    cancel = threading.Event()
    cancel.set()
    with gate.slot(cancel) as acquired:
        assert not acquired and gate.active == 0
    with gate.slot() as acquired:
        assert acquired


def test_hooks_refuse_writable_scripts_and_linked_folders(tmp_path):
    folder = tmp_path / "hooks"
    folder.mkdir()
    link = tmp_path / "linked"
    link.symlink_to(folder)
    script = folder / "test.sh"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    assert script_usable(folder, script.name)
    assert not script_usable(link, script.name)
    script.chmod(0o777)
    assert not script_usable(folder, script.name)


def test_chunked_picture_upload_is_rejected_before_spooling(client):
    response = client.post(
        "/api/pictures/upload", content=iter([b"--x\r\n", b"--x--\r\n"]),
        headers={"Content-Type": "multipart/form-data; boundary=x"},
    )
    assert response.status_code == 411


def test_custom_staging_is_never_an_export_destination(settings, tmp_path):
    from flacflow.core.export.destinations import Guard

    staging = tmp_path / "custom-staging"
    guard = Guard(settings.model_copy(update={"staging": staging}))
    assert guard.static_problem(staging) and guard.dir_problem(staging / "A")


def test_ffmpeg_restricts_each_album_input(tmp_path):
    cmd = replaygain.album_cmd([tmp_path / "first.flac", tmp_path / "second.flac"], 44100, 2)
    assert cmd.count("-protocol_whitelist") == cmd.count("-format_whitelist") == cmd.count("-i") == 2
