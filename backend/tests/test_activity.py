from pathlib import Path

from test_cleanup import export, open_ws
from test_restructure import run, tags, wait_job

BASE = "/api/export-history/activity/"


def test_reverse_export(client, settings, library):
    open_ws(client)
    export(client, ["Blue"])
    batch = client.get(BASE + "list").json()[0]["batch"]
    assert client.delete("/api/workspace?discard=true").is_success
    view = client.get(BASE + batch).json()
    assert view["ready"]
    files = [Path(i["path"]) for i in view["files"]]
    assert all(f.is_file() for f in files)
    undo = BASE + batch + "/undo"
    assert client.post(undo, params={"token": "old"}).status_code == 409
    assert client.post(undo, params={"token": view["token"]}).is_success
    assert not any(f.exists() for f in files)
    assert client.post(undo, params={"token": view["token"]}).status_code == 409
    assert len(list((settings.config / "library-recovery").iterdir())) == len(files)


def test_reverse_move_and_playlist(client, settings, make_flac):
    root = settings.export_flac
    src = make_flac(root / "old" / "track.flac", tags())
    audio = src.read_bytes()
    playlist = src.with_name("album.m3u8")
    playlist.write_bytes(b"track.flac\n")
    assert run(client, root).is_success
    wait_job(client)
    batch = client.get(BASE + "list").json()[0]["batch"]
    plan = client.get(BASE + batch).json()
    assert plan["ready"], plan
    src.parent.mkdir(exist_ok=True)
    src.write_bytes(b"occupied")
    assert client.post(BASE + batch + "/undo", params={"token": plan["token"]}).status_code == 409
    assert src.read_bytes() == b"occupied"
    src.unlink()
    assert client.post(BASE + batch + "/undo", params={"token": plan["token"]}).is_success
    assert src.read_bytes() == audio
    assert playlist.read_bytes() == b"track.flac\n"


def test_external_change_blocks_group_and_keeps_other_files(client, settings, library):
    open_ws(client)
    export(client, ["Blue"])
    batch = client.get(BASE + "list").json()[0]["batch"]
    plan = client.get(BASE + batch).json()
    files = [Path(row["path"]) for row in plan["files"]]
    files[-1].write_bytes(b"external")
    assert client.post(BASE + batch + "/undo", params={"token": plan["token"]}).status_code == 409
    assert all(f.is_file() for f in files)
    assert files[-1].read_bytes() == b"external"


def test_protected_overwrite_and_expiry(client, settings, library):
    from mutagen.flac import FLAC
    from sqlmodel import Session, select
    from test_history import export_blue

    from flacflow.core import activity
    from flacflow.db.models import Activity

    open_ws(client)
    export_blue(client, ("flac",))
    path = next(settings.export_flac.rglob("*.flac"))
    edited = FLAC(path)
    edited["GENRE"] = ["Personal"]
    edited.save()
    original = path.read_bytes()
    assert client.put(BASE + "retention?days=4").json() == 4
    view, _ = export_blue(client, ("flac",), conflict="overwrite")
    assert view["recovery_days"] == 4
    assert path.read_bytes() != original
    engine = client.app.state.engine
    with Session(engine) as session:
        row = session.exec(select(Activity).where(Activity.dest == str(path), Activity.kind == "replace")).one()
        saved = settings.config / "library-recovery" / row.backup
        assert saved.read_bytes() == original
        row.expires = "2001-01-01"
        batch = row.batch
        session.add(row)
        session.commit()
    activity.prune(engine, settings)
    assert not saved.exists()
    assert not client.get(BASE + batch).json()["ready"]


def test_changed_file_invalidates_overwrite_preview(client, settings, library):
    from test_history import export_blue, plan

    open_ws(client)
    first, _ = export_blue(client, ("flac",))
    preview = plan(client, ("flac",), first["album_ids"])
    path = next(settings.export_flac.rglob("*.flac"))
    assert preview["recovery_bytes"] >= path.stat().st_size
    path.write_bytes(b"edited")
    body = {key: preview[key] for key in ("profile_id", "destinations", "album_ids", "token")}
    assert client.post("/api/export/runs", json={**body, "conflict": "overwrite"}).status_code == 409
    assert path.read_bytes() == b"edited"


def test_corrupt_backup_blocks_undo(client, settings, library):
    from test_history import export_blue

    open_ws(client)
    export_blue(client, ("flac",))
    export_blue(client, ("flac",), conflict="overwrite")
    batch = client.get(BASE + "list").json()[0]["batch"]
    plan = client.get(BASE + batch).json()
    assert plan["ready"]
    next((settings.config / "library-recovery").iterdir()).write_bytes(b"corrupt")
    assert client.post(BASE + batch + "/undo", params={"token": plan["token"]}).status_code == 409
    assert all(Path(row["path"]).is_file() for row in plan["files"])


def test_full_recovery_volume_prevents_overwrite(client, settings, monkeypatch):
    from types import SimpleNamespace

    import pytest

    from flacflow.core import activity

    path = settings.export_flac / "original.flac"
    path.write_bytes(b"original")
    monkeypatch.setattr(activity.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(OSError), activity.record(client.app.state.engine, settings, "test", "replace", path, path):
        path.write_bytes(b"overwritten")
    assert path.read_bytes() == b"original"


def test_resume_after_restore_interrupted_before_commit(client, settings, monkeypatch):
    from flacflow.core import activity

    path = settings.export_flac / "original.txt"
    path.write_bytes(b"before")
    with activity.record(client.app.state.engine, settings, "restart", "replace", path, path):
        path.write_bytes(b"after")
    url = BASE + "restart"
    preview = client.get(url).json()
    replace = activity.os.replace

    def stop_after_replace(tmp, dest):
        replace(tmp, dest)
        if dest == path:
            raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(activity.os, "replace", stop_after_replace)
        assert client.post(url + "/undo", params={"token": preview["token"]}).status_code == 409
    assert path.read_bytes() == b"before"
    resumed = client.get(url).json()
    assert resumed["ready"] and resumed["files"][0]["state"] == "restored"
    assert client.post(url + "/undo", params={"token": resumed["token"]}).is_success
    assert not client.get(url).json()["ready"]
    assert path.read_bytes() == b"before"


def test_reconcile_only_proven_moves(client, settings):
    from sqlmodel import Session

    from flacflow.core import activity
    from flacflow.db.models import Activity

    engine = client.app.state.engine
    root = settings.export_flac
    source = root / "old"
    dest = root / "new"
    dest.write_bytes(b"music")
    digest = activity.file_sha256(dest)
    with Session(engine) as session:
        for batch, src in [("move", str(source)), ("unknown", "")]:
            session.add(Activity(batch=batch, src=src, dest=str(dest), kind="move" if src else "export",
                                 created="2026-01-01", before=digest if src else "", after=digest))
        session.commit()
    assert activity.reconcile(engine, settings) == [str(dest), str(source)]
    assert not activity.reconcile(engine, settings)
    assert client.get(BASE + "move").json()["ready"]
    assert not client.get(BASE + "unknown").json()["ready"]
    assert dest.read_bytes() == b"music" and not source.exists()


def test_indexed_move_and_undo_preserve_playlist_and_favorite(client, settings, make_flac):
    from test_library import add, refresh

    root = settings.export_flac
    src = make_flac(root / "old" / "track.flac", tags())
    folder_id = add(client, root)
    track_id = client.get("/api/library/tracks").json()["items"][0]["id"]
    route = "/api/library/shared"
    favorite = f"{route}/favorites/{track_id}"
    assert client.put(favorite, json={"starred": True}).is_success
    pl = client.post(route + "/playlists", json={"name": "Repeat", "track_ids": [track_id, track_id]}).json()
    assert run(client, root).is_success
    wait_job(client)
    batch = client.get(BASE + "list").json()[0]["batch"]
    for restore in [False, True]:
        if restore:
            preview = client.get(BASE + batch).json()
            assert client.post(BASE + batch + "/undo", params={"token": preview["token"]}).is_success
        from conftest import wait_until
        wait_until(lambda: client.get("/api/library/scan").json()["status"] != "running")
        refresh(client, folder_id)
        assert src.exists() is restore
        assert client.get(favorite).json() == {"starred": True, "available": True}
        rows = client.get(f"{route}/playlists/{pl['id']}").json()["items"]
        assert len(rows) == 2 and all(r["item"] and r["track_id"] == track_id for r in rows)


def test_separate_albums_and_warn_about_external_playlist(client, settings, library):
    open_ws(client)
    export(client, ["Blue", "Night"])
    groups = client.get(BASE + "list").json()
    assert len(groups) == 2
    one, two = [BASE + group["batch"] for group in groups]
    row = client.get(one).json()["files"][0]
    Path(row["path"]).write_bytes(b"edited")
    assert not client.get(one).json()["ready"]
    preview = client.get(two).json()
    track = next(Path(r["path"]) for r in preview["files"] if r["path"].endswith(".flac"))
    external = track.parent / "personal.m3u8"
    external.write_text(track.name + "\n")
    assert client.post(two + "/undo", params={"token": preview["token"]}).status_code == 409
    updated = client.get(two).json()
    assert updated["ready"] and updated["references"] == [str(external)]
    assert client.post(two + "/undo", params={"token": updated["token"]}).is_success
    assert external.read_text() == track.name + "\n"
    assert Path(row["path"]).read_bytes() == b"edited"


def test_undo_survives_new_device_and_inode_numbers(client, settings, library):
    from sqlmodel import Session, select

    from flacflow.db.models import Activity

    open_ws(client)
    export(client, ["Blue"])
    batch = client.get(BASE + "list").json()[0]["batch"]
    with Session(client.app.state.engine) as session:
        for row in session.exec(select(Activity).where(Activity.batch == batch)):
            row.signature = ":".join(["1", "2", *row.signature.split(":")[2:]])
        session.commit()
    assert client.get(BASE + batch).json()["ready"]
