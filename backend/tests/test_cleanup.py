from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import cleanup_post, hash_tree, wait_loaded, wait_until
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_export import paths as _paths  # noqa: F401
from test_export import plan, run_export

from flacflow.core import cleanup
from flacflow.db.models import Album, ExportItem, Track


def open_ws(client: TestClient, path: str = "Acquisti") -> None:
    assert client.post("/api/workspace/open", json={"path": path}).status_code == 202
    wait_loaded(client)


def album_id(client: TestClient, name: str) -> int:
    return next(a["id"] for a in client.get("/api/albums").json() if a["name"] == name)


def export(client: TestClient, names: list[str] | None = None) -> dict:
    ids = [album_id(client, n) for n in names] if names else None
    pl = plan(client, ("flac",), ids)
    assert pl["ok"], pl
    return run_export(client, pl)


def do_cleanup(client, run, mode, confirm=None):
    url = f"/api/export/runs/{run['id']}/cleanup"
    token = client.get(url).json()["delete_token"] if mode == "delete" else None
    return cleanup_post(client, url, json={"mode": mode, "confirm_count": confirm, "delete_token": token})


def tree(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


@pytest.mark.parametrize("damage", ["truncate", "same_size"])
def test_changed_output_blocks_delete(client, library, settings, damage):
    open_ws(client)
    run = export(client, ["Blue"])
    path = next(settings.export_flac.rglob("*.flac"))
    data = path.read_bytes()
    path.write_bytes(data[:1] if damage == "truncate" else data[:-1] + bytes([data[-1] ^ 1]))
    before = hash_tree(settings.source)
    assert do_cleanup(client, run, "delete", 4).status_code == 400
    assert hash_tree(settings.source) == before


def test_stop_during_worker_verification_keeps_every_original(client, library, settings, monkeypatch):
    import threading

    open_ws(client)
    run = export(client, ["Night"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    before = hash_tree(settings.source)
    waiting = threading.Event()
    release = threading.Event()
    digest = cleanup._sha256

    def suspend(path):
        if cleanup.verification_progress.get():
            waiting.set()
            assert release.wait(10)
        return digest(path)

    monkeypatch.setattr(cleanup, "_sha256", suspend)
    try:
        assert client.post(url, json={"mode": "delete", "confirm_count": 4, "delete_token": client.get(url).json()["delete_token"]}).status_code == 202
        assert waiting.wait(10)
        assert client.post(url + "/cancel").json()["cancelled"]
    finally:
        release.set()
    client.app.state.cleanup.join(10)
    assert hash_tree(settings.source) == before
    assert client.get(url + "/status").json()["phase"] == "error"
    assert not client.post(url + "/cancel").json()["cancelled"]


def test_new_files_after_verification_block_whole_folder_delete(client, library, settings, monkeypatch):
    open_ws(client)
    run = export(client, ["Night"])
    original = cleanup._delete_target
    incoming = settings.source / "Acquisti/OTOTOY/Night/late.flac"

    def late_file(*args):
        incoming.write_bytes(b"arrived")
        original(*args)

    monkeypatch.setattr(cleanup, "_delete_target", late_file)
    result = do_cleanup(client, run, "delete", 4)
    assert result.json()["errors"] and not result.json()["deleted"]
    assert incoming.read_bytes() == b"arrived" and len(list(incoming.parent.glob("*.flac"))) == 5


def test_keep_forgets_albums_without_touching_source(client, library, settings):
    open_ws(client)
    before = hash_tree(settings.source)
    run = export(client, ["Night"])
    phases = set()
    client.app.state.bus.listen("cleanup.progress", lambda event: phases.add(event["phase"]))
    r = do_cleanup(client, run, "keep")
    assert {"processing", "finalizing"} <= phases
    assert phases.isdisjoint({"moving", "copying", "pruning", "deleting"})
    assert r.status_code == 200 and r.json()["workspace_closed"] is False
    assert hash_tree(settings.source) == before
    assert sorted(a["name"] for a in client.get("/api/albums").json()) == ["Blue", "Live"]
    ws = client.get("/api/workspace").json()
    assert ws["album_count"] == 2 and ws["track_count"] == 7 and not ws["can_undo"]


def test_delete_whole_folder_prunes_and_keeps_others(client, library, settings):
    open_ws(client)
    run = export(client, ["Night"])
    others = hash_tree(settings.source / "Acquisti" / "Qobuz")
    blue = hash_tree(settings.source / "Acquisti" / "Nested")
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == ["Acquisti/OTOTOY/Night"] and pv["file_count"] == 4 and pv["left"] == []
    assert pv["delete_allowed"] is True and pv["forced_albums"] == []
    assert "processed_dir" not in pv and "processed_error" not in pv
    phases = set()
    client.app.state.bus.listen("cleanup.progress", lambda event: phases.add(event["phase"]))
    r = do_cleanup(client, run, "delete", 4)
    assert {"verifying", "deleting", "pruning", "finalizing"} <= phases
    assert phases.isdisjoint({"moving", "copying"})
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["deleted"] == ["Acquisti/OTOTOY/Night"] and "moved" not in rep
    src = settings.source
    assert not (src / "Acquisti/OTOTOY").exists()  # emptied parent pruned
    assert (src / "Acquisti").is_dir()  # workspace root kept
    assert hash_tree(src / "Acquisti" / "Qobuz") == others and hash_tree(src / "Acquisti" / "Nested") == blue


@pytest.mark.parametrize("when", ["before_preview", "after_preview", "in_worker"])
def test_missing_flac_preserves_sources_even_with_mp3(client, library, settings, monkeypatch, when):
    from flacflow.core import cleanup_job

    open_ws(client)
    aid = album_id(client, "Night")
    pl = plan(client, ("flac", "mp3"), [aid])
    run = run_export(client, pl)
    url = f"/api/export/runs/{run['id']}/cleanup"
    path = settings.export_flac / _paths(pl, "flac")[0]
    before = hash_tree(settings.source)
    if when == "before_preview":
        path.unlink()
    pv = client.get(url).json()
    if when == "before_preview":
        assert pv["album_ids"] == [] and pv["file_count"] == 0
        assert pv["keep_album_ids"] == [aid] and pv["archive"]["album_ids"] == [aid]
        assert pv["blocked"][0]["kind"] == "output_unavailable"
        assert str(path) in pv["blocked"][0]["reason"]
    else:
        assert pv["album_ids"] == [aid] and pv["file_count"] == 4
    if when == "after_preview":
        path.unlink()
    if when == "in_worker":
        worker = cleanup_job.execute_cleanup

        def remove_before_worker(*args, **kwargs):
            path.unlink(missing_ok=True)
            return worker(*args, **kwargs)

        monkeypatch.setattr(cleanup_job, "execute_cleanup", remove_before_worker)
    result = client.post(url, json={"mode": "delete", "confirm_count": 4, "delete_token": pv["delete_token"], "allow_delete_without_flac": True})
    if when == "in_worker":
        assert result.status_code == 202
        client.app.state.cleanup.join(10)
        state = client.get(f"{url}/status").json()
        assert state["phase"] == "error" and str(path) in state["error"]
    else:
        assert result.status_code == 400 and str(path) in result.json()["detail"]
    assert hash_tree(settings.source) == before
    assert do_cleanup(client, run, "keep").status_code == 200


@pytest.mark.parametrize("relative", [".take.flac", ".draft/take.FLAC", "take.flac", "._take.flac", ".draft/take.aac"])
def test_unexported_audio_is_left_in_place(client, library, settings, relative):
    open_ws(client)
    run = export(client, ["Night"])
    folder = settings.source / "Acquisti/OTOTOY/Night"
    audio = folder / relative
    audio.parent.mkdir(exist_ok=True)
    audio.write_bytes(next(folder.glob("*.flac")).read_bytes())
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == [] and pv["extra_files"] == []
    assert pv["left"] == [str(audio.relative_to(settings.source))]
    assert len(pv["files"]) == pv["file_count"] == 4
    assert pv["archive"]["track_count"] == 4
    assert do_cleanup(client, run, "delete", 4).status_code == 200
    assert audio.is_file()


def test_unreadable_subfolder_excludes_recursive_cleanup(client, library, settings, monkeypatch):
    open_ws(client)
    run = export(client, ["Night"])
    private = settings.source / "Acquisti/OTOTOY/Night/private"
    private.mkdir()
    audio = private / "take.flac"
    audio.write_bytes(b"untouched")
    scandir = os.scandir

    def denied(path):
        if path == private or path == str(private):
            raise PermissionError(os.fspath(private))
        return scandir(path)

    monkeypatch.setattr(os, "scandir", denied)
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == [] and pv["file_count"] == 4
    assert str(private.relative_to(settings.source)) in pv["left"]
    assert do_cleanup(client, run, "delete", 4).status_code == 200
    assert audio.read_bytes() == b"untouched"


def test_readability_checked_without_export_history(client, library, settings, monkeypatch):
    open_ws(client)
    run = export(client, ["Night"])
    wait_until(lambda: not client.app.state.exporter.is_running())
    assert client.delete("/api/export-history").status_code == 200
    output = next(settings.export_flac.rglob("*.flac"))
    url = f"/api/export/runs/{run['id']}/cleanup"
    assert client.get(url).json()["delete_allowed"]
    real_open = Path.open

    def denied(path, *args, **kwargs):
        if path == output:
            raise PermissionError(os.fspath(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", denied)
    pv = client.get(url).json()
    assert not pv["delete_allowed"] and str(output) in pv["blocked"][0]["files"]
    assert do_cleanup(client, run, "delete", 4).status_code == 400
    assert len(list((settings.source / "Acquisti/OTOTOY/Night").glob("*.flac"))) == 4


def test_keep_warns_for_regrouped_tracks_only_if_it_would_forget_them(client, library):
    open_ws(client)
    run = export(client, ["Night"])
    night = album_id(client, "Night")
    live = album_id(client, "Live")
    tid = client.get(f"/api/albums/{night}/tracks").json()["tracks"][0]["id"]
    other = client.get(f"/api/albums/{live}/tracks").json()["tracks"][0]["id"]
    assert client.patch("/api/tracks/tags", json={
        "track_ids": [other], "ops": [{"op": "set", "key": "TITLE", "values": ["Still working"]}],
    }).status_code == 200
    url = f"/api/export/runs/{run['id']}/cleanup"
    assert client.get(url).json()["unexported_album_ids"] == []
    assert client.post("/api/tracks/move", json={"track_ids": [tid], "target_album_id": live}).status_code == 200
    pv = client.get(url).json()
    assert pv["keep_album_ids"] == [night] and pv["unexported_album_ids"] == [night]
    assert pv["albums"][0]["files"] == 4  # includes the exported track now grouped under Live
    assert client.post(url, json={"mode": "keep"}).status_code == 400
    assert cleanup_post(client, url, json={"mode": "keep", "discard_album_ids": [night]}).status_code == 200
    remaining = {t["id"] for t in client.get(f"/api/albums/{live}/tracks").json()["tracks"]}
    assert other in remaining and tid not in remaining


def test_move_mode_is_gone(client, library, settings):
    open_ws(client)
    run = export(client, ["Night"])
    before = hash_tree(settings.source)
    assert do_cleanup(client, run, "move").status_code == 422
    assert hash_tree(settings.source) == before
    assert not (settings.source / "_processati").exists()


def test_delete_requires_exact_confirmation_count(client, library, settings):
    open_ws(client)
    run = export(client, ["Blue"])
    before = hash_tree(settings.source)
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    n = pv["file_count"]
    assert n == 4  # flac + AppleDouble + cover.jpg + notes.pdf: the whole folder goes
    for bad in (None, 0, n - 1, n + 1):
        r = do_cleanup(client, run, "delete", bad)
        assert r.status_code == 400
    assert hash_tree(settings.source) == before  # nothing happened
    assert len(client.get("/api/albums").json()) == 3
    r = do_cleanup(client, run, "delete", n)
    assert r.status_code == 200
    assert not (settings.source / "Acquisti/Nested").exists()  # pruned up to the workspace root
    assert (settings.source / "Acquisti").is_dir()
    assert (settings.source / "Acquisti/Qobuz/Live/CD1/01 x.flac").is_file()
    assert sorted(a["name"] for a in client.get("/api/albums").json()) == ["Live", "Night"]


def test_workspace_closed_when_nothing_remains(client, library, settings):
    open_ws(client)
    run = export(client)
    r = do_cleanup(client, run, "keep")
    assert r.json()["workspace_closed"] is True
    assert client.get("/api/workspace").json()["status"] == "empty"
    assert client.get("/api/export/runs").json() == []  # report rows go with the workspace


def test_partial_album_only_exported_tracks_are_touched(client, library, settings):
    open_ws(client)
    # move one Live track to a new album, then export only the original album
    live = album_id(client, "Live")
    tracks = client.get(f"/api/albums/{live}/tracks").json()["tracks"]
    mover = tracks[-1]["id"]
    assert client.post("/api/tracks/move", json={"track_ids": [mover], "target_album_id": None}).status_code == 200
    albums = client.get("/api/albums").json()
    remaining = next(a for a in albums if a["id"] == live)
    pl = plan(client, ("flac",), [live])
    assert pl["ok"], pl
    run = run_export(client, pl)
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == [] and len(pv["files"]) == remaining["track_count"]
    assert len(pv["left"]) == 1  # the other album's track stays
    left_file = settings.source / pv["left"][0]
    r = do_cleanup(client, run, "delete", pv["file_count"])
    assert r.status_code == 200
    assert left_file.is_file()  # not exported -> never deleted
    assert r.json()["left"] == pv["left"]
    still = [t["id"] for a in client.get("/api/albums").json() for t in client.get(f"/api/albums/{a['id']}/tracks").json()["tracks"]]
    assert mover in still
    # deleting a CD folder that emptied is pruned only when empty: CD1/CD2 still exist if they hold the left file
    assert sum(1 for p in (settings.source / "Acquisti/Qobuz/Live").rglob("*.flac")) == 1


def test_errors_block_album_cleanup(client, library, settings):
    open_ws(client)
    run = export(client)
    with Session(client.app.state.engine) as s:
        target = next(a for a in s.exec(select(Album)).all() if a.folder_rel.endswith("Blue"))
        target_id = target.id
        it = s.exec(select(ExportItem).where(ExportItem.album_id == target_id)).first()
        it.status = "error"
        s.add(it)
        s.commit()
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert target_id not in pv["album_ids"] and any(b["album_id"] == target_id for b in pv["blocked"])
    before = hash_tree(settings.source / "Acquisti" / "Nested")
    assert do_cleanup(client, run, "delete", pv["file_count"]).status_code == 200
    assert hash_tree(settings.source / "Acquisti" / "Nested") == before
    assert [a["name"] for a in client.get("/api/albums").json()] == ["Blue"]


def test_never_touches_outside_workspace_root(client, library, settings):
    # workspace = Acquisti/Nested only; tamper the DB so a track/folder points elsewhere
    open_ws(client, "Acquisti/Nested")
    pl = plan(client, ("flac",))
    run = run_export(client, pl)
    outside = settings.source / "Acquisti" / "Qobuz" / "Live" / "CD1" / "01 x.flac"
    outside_dir = outside.parent.parent
    snap = hash_tree(outside_dir)
    with Session(client.app.state.engine) as s:
        t = s.exec(select(Track)).first()
        t.rel_path = "Acquisti/Qobuz/Live/CD1/01 x.flac"
        s.add(t)
        a = s.exec(select(Album)).first()
        a.folder_rel = "Acquisti/Qobuz/Live"
        s.add(a)
        s.commit()
    r = do_cleanup(client, run, "delete", 1)
    assert r.status_code in (200, 400)
    assert hash_tree(outside_dir) == snap
    assert outside.is_file()


def test_prune_stops_at_root(tmp_path):
    root = tmp_path / "ws"
    (root / "a" / "b").mkdir(parents=True)
    cleanup._prune_empty(root / "a" / "b", root)
    assert root.is_dir() and not (root / "a").exists()
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "keep.txt").write_text("x")
    cleanup._prune_empty(root / "a" / "b", root)
    assert (root / "a" / "keep.txt").exists()


def test_only_cleanup_module_writes_to_source():
    """Static guard: cleanup.py (delete and archive, DESIGN 12.7) is the only module that
    mutates the source tree; the export code, the history and the settings never do."""
    import re

    pkg = Path(cleanup.__file__).parent
    pat = re.compile(r"settings\.source[^\n]*\.(unlink|rmdir|rename|replace|write_bytes|write_text|mkdir)\(")
    # moving / deleting whole trees is the same privilege: shutil.move/rmtree/copytree and os.rename
    # are confined to cleanup.py outside the cache/temp code that never receives a source path
    tree_ops = re.compile(r"shutil\.(move|copytree)\(|os\.rename\(|\b(ArchiveMove)\(")
    # restructure.py (Applica struttura, DESIGN 14.7) renames inside the export roots only: its folder
    # is checked by the Guard, which refuses the source folder, the config folder and the others
    allowed_tree_ops = {"cleanup.py", "restructure.py"}
    for p in pkg.rglob("*.py"):
        if p.name == "cleanup.py":
            continue
        text = p.read_text()
        assert not pat.search(text), p
        if p == pkg / "export" / "publication.py":
            # The Windows no-replace operation renames a verified .part file within
            # one player directory. Keep every other tree operation forbidden here.
            assert [m.group() for m in tree_ops.finditer(text)] == ["os.rename("]
        else:
            assert p.name in allowed_tree_ops or not tree_ops.search(text), p


def test_cleanup_waits_for_the_export_tail(client, library, settings):
    """The run row is final before the thread sends notifications and the media hook: a cleanup
    arriving in that window waits for the tail instead of answering 409."""
    import threading

    exporter = client.app.state.exporter
    release = threading.Event()
    exporter.on_done = lambda *_a: release.wait(2)  # a slow tail
    open_ws(client)
    run = export(client)
    r = do_cleanup(client, run, "keep")
    assert r.status_code == 200, r.text
    assert r.json()["workspace_closed"] is True


def test_delete_checks_source_bytes_even_with_original_timestamp(client, library, settings):
    from mutagen.flac import FLAC

    open_ws(client)
    run = export(client, ["Blue"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    pv = client.get(url).json()
    path = next((library / "Nested/Rina/Blue").glob("*.flac"))
    st = path.stat()
    audio = FLAC(path)
    audio["CUSTOM"] = "changed"
    audio.save()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert path.stat().st_size == st.st_size
    before = hash_tree(settings.source)
    assert not client.get(url).json()["delete_allowed"]
    assert client.post(url, json={"mode": "delete", "confirm_count": pv["file_count"],
                                  "delete_token": pv["delete_token"]}).status_code == 400
    assert hash_tree(settings.source) == before


@pytest.mark.parametrize("when", ["before_post", "in_worker"])
def test_delete_binds_confirmation_to_exact_extras(client, library, settings, monkeypatch, when):
    from flacflow.core import cleanup_job

    open_ws(client)
    run = export(client, ["Blue"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    pv = client.get(url).json()
    folder = library / "Nested/Rina/Blue"
    request = {"mode": "delete", "confirm_count": pv["file_count"]}
    assert client.post(url, json=request).status_code == 400
    request["delete_token"] = pv["delete_token"]
    worker = cleanup_job.execute_cleanup

    def swap():
        (folder / "notes.pdf").unlink()
        (folder / "invoice.pdf").write_bytes(b"new")
        return hash_tree(settings.source)

    if when == "before_post":
        before = swap()
        assert client.get(url).json()["file_count"] == pv["file_count"]
        assert client.post(url, json=request).status_code == 400
    else:
        def change_before_run(*args, **kwargs):
            nonlocal before
            before = swap()
            return worker(*args, **kwargs)

        monkeypatch.setattr(cleanup_job, "execute_cleanup", change_before_run)
        assert client.post(url, json=request).status_code == 202
        client.app.state.cleanup.join(10)
        assert client.get(url + "/status").json()["error"]
    assert hash_tree(settings.source) == before


def test_delete_refuses_legacy_export_without_source_digest(client, library, settings):
    open_ws(client)
    run = export(client, ["Blue"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    pv = client.get(url).json()
    with Session(client.app.state.engine) as s:
        item = s.exec(select(ExportItem).where(ExportItem.run_id == run["id"], ExportItem.kind == "track")).first()
        assert item and item.source_sha256
        item.source_sha256 = None
        s.add(item)
        s.commit()
    before = hash_tree(settings.source)
    assert not client.get(url).json()["delete_allowed"]
    assert client.post(url, json={"mode": "delete", "confirm_count": pv["file_count"],
                                  "delete_token": pv["delete_token"]}).status_code == 400
    assert hash_tree(settings.source) == before
