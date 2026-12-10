from __future__ import annotations

from pathlib import Path

from conftest import cleanup_post, hash_tree, wait_loaded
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
    return cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": mode, "confirm_count": confirm})


def tree(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


def test_keep_forgets_albums_without_touching_source(client, library, settings):
    open_ws(client)
    before = hash_tree(settings.source)
    run = export(client, ["Night"])
    r = do_cleanup(client, run, "keep")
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
    r = do_cleanup(client, run, "delete", 4)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["deleted"] == ["Acquisti/OTOTOY/Night"] and "moved" not in rep
    src = settings.source
    assert not (src / "Acquisti/OTOTOY").exists()  # emptied parent pruned
    assert (src / "Acquisti").is_dir()  # workspace root kept
    assert hash_tree(src / "Acquisti" / "Qobuz") == others and hash_tree(src / "Acquisti" / "Nested") == blue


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
