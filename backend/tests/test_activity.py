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
