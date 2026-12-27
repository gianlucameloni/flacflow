"""Archive of the originals (DESIGN 12.7)."""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path

import pytest
from conftest import hash_tree, txt
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_cleanup import album_id, do_cleanup, export, open_ws, tree
from test_export import plan, run_export, std_profile
from test_export_roots import alias  # noqa: F401  (fixture)
from test_integrity import corrupt_library

from flacflow.core import cleanup, general
from flacflow.core.export import destinations as dst
from flacflow.db.models import ArchiveMove, ExportItem, HistoryFile
from flacflow.main import create_app
from flacflow.settings import Settings


@pytest.fixture
def arch(tmp_path: Path) -> Path:
    return tmp_path / "archive"


@pytest.fixture
def asettings(tmp_path: Path, settings: Settings, arch: Path) -> Settings:
    return Settings(
        source=settings.source,
        export_flac=settings.export_flac,
        export_mp3=settings.export_mp3,
        config=settings.config,
        archive_roots=str(arch),
    )


@pytest.fixture
def aclient(asettings: Settings):
    with TestClient(create_app(asettings)) as c:
        yield c


def set_archive(client: TestClient, path: str):
    return client.put("/api/settings/general", json={"archive_dir": path})


def archive(client: TestClient, run: dict):
    return do_cleanup(client, run, "archive")


# ------------------------------------------------------------------ roots and setting


def test_missing_export_and_hidden_track_allow_only_individual_archive_moves(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    next(settings.export_flac.rglob("*.flac")).unlink()
    folder = settings.source / "Acquisti/OTOTOY/Night"
    private = folder / ".take.flac"
    private.write_bytes(next(folder.glob("*.flac")).read_bytes())
    original = private.read_bytes()
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert not pv["delete_allowed"] and pv["archive"]["allowed"]
    assert {m["kind"] for m in pv["archive"]["moves"]} == {"file"}
    result = archive(aclient, run)
    assert result.status_code == 200 and len(result.json()["moved"]) == 4
    assert private.read_bytes() == original and not (arch / private.relative_to(settings.source)).exists()


def test_no_archive_roots_by_default(client, settings):
    assert settings.archive_root_paths == []
    assert client.get("/api/config").json()["archive_roots"] == []
    r = set_archive(client, str(settings.source.parent / "archive"))
    assert r.status_code == 400 and "volume d'archivio" in r.json()["detail"]
    assert set_archive(client, "").status_code == 200  # clearing is always fine


def test_startup_creates_archive_roots_and_config_lists_them(aclient, arch):
    assert arch.is_dir()
    roots = aclient.get("/api/config").json()["archive_roots"]
    assert roots == [{"path": str(arch), "exists": True, "writable": True, "error": None, "warning": None}]
    g = aclient.get("/api/settings/general").json()
    # exactly one archive root: it is the default archive folder until the user chooses another or clears it
    assert g["archive_dir"] == str(arch) and g["archive_roots"] == roots
    assert set_archive(aclient, "").status_code == 200
    assert aclient.get("/api/settings/general").json()["archive_dir"] == ""  # an explicit clear stays cleared


def test_archive_dir_is_not_defaulted_with_several_roots(tmp_path, settings):
    a, b = tmp_path / "a1", tmp_path / "a2"
    s = Settings(source=settings.source, export_flac=settings.export_flac, export_mp3=settings.export_mp3,
                 config=settings.config, archive_roots=f"{a},{b}")
    with TestClient(create_app(s)) as c:
        assert c.get("/api/settings/general").json()["archive_dir"] == ""


def test_archive_dir_validation(aclient, arch, settings, tmp_path):
    ok = set_archive(aclient, str(arch / "Originali"))
    assert ok.status_code == 200 and ok.json()["archive_dir"] == str(arch / "Originali")
    assert set_archive(aclient, str(arch)).status_code == 200  # the root itself
    for bad, why in (
        ("relativo/x", "assoluto"),
        (str(arch / ".." / "x"), "«..»"),
        (str(tmp_path / "altrove"), "fuori dalle radici"),
        (str(settings.source), "fuori dalle radici"),
    ):
        r = set_archive(aclient, bad)
        assert r.status_code == 400 and why in r.json()["detail"], (bad, r.text)
    assert aclient.get("/api/settings/general").json()["archive_dir"] == str(arch)  # unchanged


def test_archive_root_overlapping_export_source_config_is_flagged(tmp_path, settings):
    export = tmp_path / "export"
    cases = {
        "inside export root": str(export / "arch"),
        "equal export root": str(export),
        "containing export root": str(tmp_path),
        "inside source": str(settings.source / "arch"),
        "inside config": str(settings.config / "arch"),
    }
    for label, root in cases.items():
        s = Settings(source=settings.source, config=settings.config, export_roots=str(export),
                     archive_roots=root)
        st = dst.check_roots(s, kind="archive")[0]
        assert st.error and "si sovrappone" in txt(st.error), label
    # the export side refuses to sit in the archive as well
    s = Settings(source=settings.source, config=settings.config, export_roots=str(tmp_path / "a" / "e"),
                 archive_roots=str(tmp_path / "a"))
    assert "si sovrappone" in txt(dst.check_roots(s)[0].error or "")
    base, err = dst.validate_base(s, dst.Guard(s), str(tmp_path / "a" / "e" / "x"), "flac")
    assert base is None or err is None  # inside its own root, but the root already reports the clash


def test_archive_dir_cannot_overlap_export_bases_or_workspace(tmp_path, settings, library, make_flac):
    root = tmp_path / "arch"
    s = Settings(source=settings.source, config=settings.config, export_roots=str(root / "exp"),
                 archive_roots=str(root))
    with TestClient(create_app(s)) as c:
        # the export root lies inside the archive root: the archive folder may not contain it
        assert set_archive(c, str(root)).status_code == 400
        assert set_archive(c, str(root / "exp")).status_code == 400
        assert set_archive(c, str(root / "exp" / "sub")).status_code == 400
        assert set_archive(c, str(root / "ok")).status_code == 200


def test_archive_dir_alias_by_identity_is_refused(alias, aclient, arch, asettings, settings):  # noqa: F811
    """The source mounted a second time inside the archive root (same st_dev/st_ino)."""
    mnt = alias(arch / "mounted-source")
    mnt.mkdir()
    for p in (mnt, mnt / "x"):
        r = set_archive(aclient, str(p))
        assert r.status_code == 400 and "montata con un altro nome" in r.json()["detail"], r.text
    assert set_archive(aclient, str(arch / "fine")).status_code == 200
    # the archive root itself contains the aliased source
    assert dst.check_roots(asettings, kind="archive")[0].error


def test_export_base_inside_archive_root_is_refused(aclient, arch):
    p = std_profile(aclient)
    r = aclient.put(f"/api/export-profiles/{p['id']}", json={
        "name": p["name"], "flac": {**p["flac"], "base_path": str(arch / "x")}, "mp3": p["mp3"]})
    assert r.status_code == 400  # outside the export roots, and clear of the archive anyway


def test_archive_picker_endpoints(aclient, arch):
    r = aclient.get("/api/export/folders", params={"kind": "archive"}).json()
    assert [e["path"] for e in r["entries"]] == [str(arch)] and r["entries"][0]["is_root"]
    # the export roots are not listed for the archive picker and vice versa
    assert aclient.get("/api/export/folders", params={"kind": "archive", "path": str(arch.parent / "export")}).status_code == 400
    r = aclient.post("/api/export/folders", json={"parent": str(arch), "name": "Originali", "kind": "archive"})
    assert r.status_code == 201 and (arch / "Originali").is_dir()
    assert aclient.post("/api/export/folders", json={"parent": str(arch.parent), "name": "x", "kind": "archive"}).status_code == 400
    sub = aclient.get("/api/export/folders", params={"kind": "archive", "path": str(arch)}).json()
    assert [e["name"] for e in sub["entries"]] == ["Originali"]
    exp = aclient.get("/api/export/folders").json()
    assert all(str(arch) not in e["path"] for e in exp["entries"])


# ------------------------------------------------------------------ settings import / export


def test_settings_file_roundtrip_and_portable_fallback(aclient, arch, client):
    assert set_archive(aclient, str(arch / "Originali")).status_code == 200
    doc = aclient.get("/api/settings/file").json()
    assert doc["general"]["archive_dir"] == str(arch / "Originali")
    r = aclient.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200 and r.json()["warnings"] == []
    assert aclient.get("/api/settings/general").json()["archive_dir"] == str(arch / "Originali")
    # another installation without archive roots / other path: empty + warning
    bad = {**doc, "general": {**doc["general"], "archive_dir": "/mnt/elsewhere/Originali"}}
    pv = aclient.post("/api/settings/file/preview", json={"document": bad, "mode": "replace"}).json()
    assert pv["valid"] and any("cartella d'archivio" in w for w in pv["warnings"])
    r = aclient.post("/api/settings/file/import", json={"document": bad, "mode": "replace"})
    assert r.status_code == 200 and any("archivio" in w for w in r.json()["warnings"])
    assert aclient.get("/api/settings/general").json()["archive_dir"] == ""
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200 and any("archivio" in w for w in r.json()["warnings"])
    assert client.get("/api/settings/general").json()["archive_dir"] == ""
    bad2 = {**doc, "general": {**doc["general"], "archive_dir": 5}}
    assert not aclient.post("/api/settings/file/preview", json={"document": bad2, "mode": "replace"}).json()["valid"]


# ------------------------------------------------------------------ the move


def test_archive_whole_folder_same_device(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    others = hash_tree(settings.source / "Acquisti" / "Qobuz")
    original = hash_tree(settings.source / "Acquisti" / "OTOTOY" / "Night")
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    a = pv["archive"]
    assert a["configured"] and a["allowed"] and a["archive_dir"] == str(arch)
    # the path is kept from the source root by default (DESIGN 18.6): Acquisti/OTOTOY/Night
    assert a["moves"] == [{"from": "Acquisti/OTOTOY/Night", "to": str(arch / "Acquisti/OTOTOY/Night"), "kind": "folder"}]
    r = archive(aclient, run)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["mode"] == "archive" and rep["errors"] == [] and rep["deleted"] == []
    assert rep["moved"] == [{"from": "Acquisti/OTOTOY/Night", "to": str(arch / "Acquisti/OTOTOY/Night"),
                             "kind": "folder", "files": 4, "renamed": False, "renamed_files": 0,
                             "overwritten": 0, "skipped": 0}]
    # moved unchanged; the emptied parent pruned, workspace root and the rest untouched
    assert hash_tree(arch / "Acquisti" / "OTOTOY" / "Night") == original
    assert not (settings.source / "Acquisti/OTOTOY").exists() and (settings.source / "Acquisti").is_dir()
    assert hash_tree(settings.source / "Acquisti" / "Qobuz") == others
    assert sorted(a["name"] for a in aclient.get("/api/albums").json()) == ["Blue", "Live"]
    # persisted in the run report and the history
    assert aclient.get(f"/api/export/runs/{run['id']}").json()["cleanup"]["moved"] == rep["moved"]
    with Session(aclient.app.state.engine) as s:
        m = s.exec(select(ArchiveMove)).one()
        assert (m.src_rel, m.archive_rel, m.is_dir, m.files) == ("Acquisti/OTOTOY/Night", "Acquisti/OTOTOY/Night", True, 4)
        assert m.archived_path == str(arch / "Acquisti/OTOTOY/Night") and m.export_run_id == run["id"]
        assert m.history_run_id is not None
    h = aclient.get("/api/export-history").json()
    assert h["archive"][0]["from"] == "Acquisti/OTOTOY/Night" and h["archive"][0]["to"] == str(arch / "Acquisti/OTOTOY/Night")
    assert h["runs"][0]["archived"] == 1


def test_missing_archive_folder_is_created_below_the_root(aclient, library, settings, arch):
    target = arch / "Originali" / "2026"
    assert set_archive(aclient, str(target)).status_code == 200 and not target.exists()
    open_ws(aclient)
    run = export(aclient, ["Night"])
    rep = archive(aclient, run).json()
    assert rep["errors"] == [] and (target / "Acquisti" / "OTOTOY" / "Night").is_dir()
    assert rep["archive_dir"] == str(target)


@pytest.mark.parametrize("with_roots", [False, True])
def test_archive_not_configured_or_without_roots_is_refused(request, library, settings, with_roots):
    c = request.getfixturevalue("aclient" if with_roots else "client")
    if with_roots:
        assert set_archive(c, "").status_code == 200  # cleared on purpose: the single root is no longer the default
    open_ws(c)
    run = export(c, ["Night"])
    before = hash_tree(settings.source)
    pv = c.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["archive"]["configured"] is False and pv["archive"]["allowed"] is False
    assert pv["archive"]["roots_configured"] is with_roots
    r = archive(c, run)
    assert r.status_code == 400 and "archivio" in r.json()["detail"]
    assert hash_tree(settings.source) == before


def test_existing_destination_folder_is_merged_and_never_overwritten(aclient, library, settings, arch):
    """Changed from the name-clash test: an existing folder is no conflict any more (DESIGN 18.6), the files
    move into it and what is there stays; only a file at the same path is a conflict (kept both by default)."""
    set_archive(aclient, str(arch))
    dest = arch / "Acquisti" / "OTOTOY" / "Night"
    dest.mkdir(parents=True)
    (dest / "keep.txt").write_text("precious")
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()["archive"]
    assert pv["moves"][0]["to"] == str(dest) and pv["conflict_count"] == 0
    rep = archive(aclient, run).json()
    assert rep["errors"] == [] and rep["moved"][0]["to"] == str(dest) and rep["moved"][0]["files"] == 4
    assert (dest / "keep.txt").read_text() == "precious"
    assert len(list(dest.glob("*.flac"))) == 4
    assert not (settings.source / "Acquisti/OTOTOY").exists()


def test_partial_album_moves_only_exported_files(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    live = album_id(aclient, "Live")
    mover = aclient.get(f"/api/albums/{live}/tracks").json()["tracks"][-1]["id"]
    assert aclient.post("/api/tracks/move", json={"track_ids": [mover], "target_album_id": None}).status_code == 200
    pl = plan(aclient, ("flac",), [live])
    run = run_export(aclient, pl)
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["archive"]["left"] == pv["left"] and len(pv["left"]) == 1
    left = settings.source / pv["left"][0]
    rep = archive(aclient, run).json()
    assert rep["errors"] == [] and rep["left"] == pv["left"]
    assert left.is_file()  # not exported -> stays
    assert {m["kind"] for m in rep["moved"]} == {"file"}
    assert len(rep["moved"]) == len(pv["files"])
    for m in rep["moved"]:
        assert Path(m["to"]).is_file() and not (settings.source / m["from"]).exists()
        assert Path(m["to"]).is_relative_to(arch / "Acquisti" / "Qobuz" / "Live")
    with Session(aclient.app.state.engine) as s:
        assert all(not m.is_dir for m in s.exec(select(ArchiveMove)).all())


def test_forced_albums_can_be_archived_but_not_deleted(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    t = corrupt_library(aclient, library)
    p = std_profile(aclient)
    pl = aclient.post("/api/export/plan", json={"profile_id": p["id"], "destinations": ["flac"],
                                                  "force_tracks": [t["id"]]}).json()
    run = run_export(aclient, pl, force_tracks=[t["id"]])
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    forced = pv["forced_albums"][0]["album_id"]
    assert forced not in pv["album_ids"] and forced in pv["archive"]["album_ids"]
    assert pv["archive"]["allowed"] is True
    corrupt_bytes = (settings.source / "Acquisti/Nested/Rina/Blue/01 a.flac").read_bytes()
    rep = archive(aclient, run).json()
    assert rep["errors"] == [] and "Acquisti/Nested/Rina/Blue" in [m["from"] for m in rep["moved"]]
    assert (arch / "Acquisti/Nested/Rina/Blue/01 a.flac").read_bytes() == corrupt_bytes  # as is, corrupt too
    assert not (settings.source / "Acquisti/Nested").exists()


@pytest.mark.parametrize("why", ["verify_failed", "modified"])
def test_unsafe_albums_are_never_archived(aclient, library, settings, arch, why):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Blue"])
    if why == "verify_failed":
        with Session(aclient.app.state.engine) as s:
            it = s.exec(select(ExportItem).where(ExportItem.kind == "track")).first()
            it.status = "verify_failed"
            s.add(it)
            s.commit()
    else:
        aid = album_id(aclient, "Blue")
        tid = aclient.get(f"/api/albums/{aid}/tracks").json()["tracks"][0]["id"]
        aclient.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "set", "key": "TITLE", "values": ["Changed"]}]})
    before = hash_tree(settings.source)
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["archive"]["album_ids"] == [] and pv["archive"]["allowed"] is False and pv["blocked"]
    r = archive(aclient, run)
    assert r.status_code == 400
    assert hash_tree(settings.source) == before and not any(arch.rglob("*.flac"))


def test_cross_device_corrupt_zip_survives(tmp_path, monkeypatch):
    archive = tmp_path / "archive"
    archive.mkdir()
    source = tmp_path / "purchase.zip"
    source.write_bytes(b"purchase")
    _exdev(monkeypatch, archive)
    monkeypatch.setattr(shutil, "copyfileobj", lambda src, dest, length: dest.write(b"corrupt!"))
    with pytest.raises(cleanup.CleanupError):
        cleanup._move_into_archive(source, archive / source.name, archive)
    assert source.read_bytes() == b"purchase" and not any(archive.iterdir())


def test_archive_late_file_survives_failed_rename(tmp_path, monkeypatch):
    src, dest = tmp_path / "source", tmp_path / "destination"
    src.write_bytes(b"original")
    rename = cleanup.rename_exclusive

    def intervene(*args):
        dest.write_bytes(b"arrived")
        return rename(*args)

    monkeypatch.setattr(cleanup, "rename_exclusive", intervene)
    with pytest.raises(FileExistsError):
        cleanup._move_into_archive(src, dest, tmp_path)
    assert src.read_bytes() == b"original" and dest.read_bytes() == b"arrived"


def test_cross_device_copy_verify_delete(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    original = hash_tree(settings.source / "Acquisti" / "OTOTOY" / "Night")
    renames: list[str] = []
    real = cleanup.rename_exclusive

    def exdev(src, dst, *a, **k):
        renames.append(str(src))
        if str(dst).startswith(str(arch)):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(cleanup, "rename_exclusive", exdev)
    phases = set()
    aclient.app.state.bus.listen("cleanup.progress", lambda event: phases.add(event["phase"]))
    rep = archive(aclient, run).json()
    assert {"copying", "pruning", "finalizing"} <= phases
    assert phases.isdisjoint({"moving"})
    assert renames and rep["errors"] == [] and rep["moved"][0]["files"] == 4
    assert hash_tree(arch / "Acquisti" / "OTOTOY" / "Night") == original
    assert not (settings.source / "Acquisti/OTOTOY").exists()


def _exdev(monkeypatch, arch: Path) -> None:
    real = cleanup.rename_exclusive

    def exdev(src, dst, *a, **k):
        if str(dst).startswith(str(arch)):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(cleanup, "rename_exclusive", exdev)


def test_cross_device_verify_failure_rolls_back_and_keeps_source(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    before = hash_tree(settings.source)
    _exdev(monkeypatch, arch)
    real_copy = shutil.copyfileobj
    calls = {"n": 0}

    def bad_copy(src, dest, length):
        out = real_copy(src, dest, length)
        calls["n"] += 1
        if calls["n"] == 3:  # same size, different audio bytes
            dest.seek(-1, os.SEEK_CUR)
            dest.write(bytes([Path(src.name).read_bytes()[-1] ^ 0xFF]))
        return out

    monkeypatch.setattr(cleanup.shutil, "copyfileobj", bad_copy)
    r = archive(aclient, run)
    assert r.status_code == 200
    rep = r.json()
    assert rep["moved"] == [] and len(rep["failed"]) == 1
    assert rep["failed"][0]["from"] == "Acquisti/OTOTOY/Night" and "sha256" in rep["failed"][0]["reason"]
    assert hash_tree(settings.source) == before  # source intact
    assert tree(arch) == set()  # copy and the directories it created are gone
    assert len(aclient.get("/api/albums").json()) == 3  # nothing forgotten
    with Session(aclient.app.state.engine) as s:
        assert s.exec(select(ArchiveMove)).first() is None


def test_copy_failure_midway_rolls_back(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    before = hash_tree(settings.source)
    _exdev(monkeypatch, arch)
    real_copy = shutil.copyfileobj
    n = {"i": 0}

    def flaky(src, dest, length):
        n["i"] += 1
        if n["i"] == 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_copy(src, dest, length)

    monkeypatch.setattr(cleanup.shutil, "copyfileobj", flaky)
    rep = archive(aclient, run).json()
    assert rep["moved"] == [] and len(rep["failed"]) == 1
    assert hash_tree(settings.source) == before and tree(arch) == set()


def test_symlinks_are_never_followed(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    night = settings.source / "Acquisti/OTOTOY/Night"
    outside = settings.source.parent / "secret.txt"
    outside.write_text("secret")
    (night / "link.txt").symlink_to(outside)
    # a symlink appeared after the plan was made: the whole-folder rule is re-evaluated by the plan,
    # so the folder is not moved as a whole; the exported files are moved one by one at most
    rep = archive(aclient, run).json()
    assert outside.read_text() == "secret"
    assert not any(p.is_symlink() for p in arch.rglob("*"))
    assert (night / "link.txt").is_symlink()  # untouched, still there
    assert rep["mode"] == "archive"


def test_copy_refuses_symlink_inside_tree(tmp_path):
    src = tmp_path / "s"
    (src / "d").mkdir(parents=True)
    (src / "d" / "a.flac").write_bytes(b"x")
    (src / "d" / "l").symlink_to(tmp_path)
    with pytest.raises(cleanup.CleanupError):
        cleanup._copy_verified(src, tmp_path / "dest")


def test_destination_identity_is_rechecked_before_writing(aclient, library, settings, arch, monkeypatch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    before = hash_tree(settings.source)
    # after validation the archive folder turns out to be the source (mount changed): refused
    real = dst.Guard.dir_problem

    def hostile(self, d):
        if Path(d).resolve() == arch.resolve():
            return None
        return "Destinazione dentro la cartella sorgente: non si scrive mai nella sorgente"

    monkeypatch.setattr(dst.Guard, "dir_problem", hostile)
    rep = archive(aclient, run).json()
    monkeypatch.setattr(dst.Guard, "dir_problem", real)
    assert rep["moved"] == [] and "sorgente" in rep["failed"][0]["reason"]
    assert hash_tree(settings.source) == before and tree(arch) == set()
    # and when the archive folder itself is the problem nothing is even attempted
    monkeypatch.setattr(dst.Guard, "dir_problem", lambda self, d: "Destinazione dentro la cartella sorgente")
    r = archive(aclient, run)
    assert r.status_code == 400 and hash_tree(settings.source) == before


def test_prune_removes_an_emptied_workspace_root_but_never_the_top_level_folder(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient, "Acquisti/Nested")
    run = export(aclient)
    rep = archive(aclient, run).json()
    assert rep["errors"] == []
    # workspace root Acquisti/Nested (e.g. HDtracks/Artist) is left empty: it goes; Acquisti/ (top level) stays
    assert not (settings.source / "Acquisti/Nested").exists()
    assert (settings.source / "Acquisti").is_dir()
    assert (settings.source / "Acquisti/Qobuz").is_dir()
    assert (arch / "Acquisti/Nested/Rina/Blue/01 a.flac").is_file()


# ------------------------------------------------------------------ history


def test_archive_moves_are_information_only(tmp_path, asettings, library, settings, arch):
    """The archive move is recorded in the report and, as information, in the history; nothing reads
    it back (DESIGN 14.2, 14.5): a later workspace on the archive starts from scratch."""
    with TestClient(create_app(asettings)) as c:
        set_archive(c, str(arch))
        open_ws(c)
        pl = plan(c, ("flac",), [album_id(c, "Night")])
        run = run_export(c, pl)
        r = archive(c, run)
        assert r.status_code == 200 and r.json()["moved"]
        info = c.get("/api/export-history").json()
        assert info["archive"] and info["archive"][0]["to"].startswith(str(arch))
        assert c.delete("/api/workspace").status_code == 204
    s2 = Settings(source=arch, export_roots=str(settings.export_flac.parent), config=settings.config)
    with TestClient(create_app(s2)) as c2:
        b = {e["name"]: e for e in c2.get("/api/browse", params={"path": "Acquisti"}).json()["entries"]}
        assert "exported" not in b["OTOTOY"]
        open_ws(c2, "Acquisti/OTOTOY")
        night = next(a for a in c2.get("/api/albums").json() if a["name"] == "Night")
        assert "exported" not in night
        p = std_profile(c2)
        other = settings.export_flac.parent / "flac2"
        r = c2.put(f"/api/export-profiles/{p['id']}", json={
            "name": p["name"], "flac": {**p["flac"], "base_path": str(other)}, "mp3": p["mp3"]})
        assert r.status_code == 200, r.text
        pl2 = plan(c2, ("flac",), [night["id"]])
        assert "previous_exports" not in pl2 and pl2["existing_count"] == 0


def _hist(c: TestClient) -> list[HistoryFile]:
    with Session(c.app.state.engine) as s:
        return list(s.exec(select(HistoryFile).order_by(HistoryFile.id)).all())


def test_forgetting_history_drops_the_moves(aclient, library, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient)
    run = export(aclient, ["Night"])
    archive(aclient, run)
    hid = aclient.get("/api/export-history").json()["runs"][0]["id"]
    assert aclient.delete(f"/api/export-history/{hid}").status_code == 200
    assert aclient.get("/api/export-history").json()["archive"] == []
    assert (arch / "Acquisti" / "OTOTOY" / "Night").is_dir()  # files never touched


def test_view_reports_a_stored_dir_that_stopped_validating(aclient, arch, asettings):
    set_archive(aclient, str(arch / "x"))
    with Session(aclient.app.state.engine) as s:
        other = Settings(source=asettings.source, config=asettings.config, archive_roots=str(arch.parent / "other"))
        v = general.view(s, other)
        assert v["archive_dir"] == str(arch / "x") and "fuori dalle radici" in txt(v["archive_error"])


def test_archived_rel_files_loose_in_the_anchor_keep_the_album_folder():
    from flacflow.core.archive_rules import archived_rel

    kw = {"is_zip": False, "source_name": "source"}
    # source_root: the whole path; a file directly in the source root keeps the source's name
    assert archived_rel("Qobuz/A/B", "Qobuz/A/B", None, "source_root", is_dir=True, **kw) == Path("Qobuz/A/B")
    assert archived_rel("x.flac", "", None, "source_root", is_dir=False, **kw) == Path("source/x.flac")
    # a loose file of an album keeps its place
    assert archived_rel("Qobuz/A/B/CD1/x.flac", "Qobuz/A/B", None, "source_root", is_dir=False, **kw) == Path("Qobuz/A/B/CD1/x.flac")


def test_archive_removes_the_emptied_purchase_folder_but_not_a_non_empty_one(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient, "Acquisti/Nested")
    (settings.source / "Acquisti/Nested/Rina/notes.txt").write_text("keep me")  # not exported: not empty
    run = export(aclient)
    assert archive(aclient, run).json()["errors"] == []
    assert (settings.source / "Acquisti/Nested/Rina").is_dir()  # still holds a file: nothing is forced
    assert not list((settings.source / "Acquisti/Nested").rglob("*.flac"))


def test_archive_never_removes_the_source_root(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    open_ws(aclient, "")
    run = export(aclient)
    archive(aclient, run)
    assert settings.source.is_dir()


def test_archive_keeps_an_emptied_container_workspace_root(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    # container: "Acquisti" holds several albums; archiving them all leaves the inbox, empty
    open_ws(aclient, "Acquisti")
    run = export(aclient)
    assert archive(aclient, run).json()["errors"] == []
    acquisti = settings.source / "Acquisti"
    assert acquisti.is_dir() and not list(acquisti.rglob("*.flac"))


def test_archive_removes_an_album_folder_that_is_the_workspace_root(aclient, library, settings, arch):
    set_archive(aclient, str(arch))
    for extra in ("cover.jpg", "notes.pdf", "._cover.jpg"):  # leftovers keep a folder alive: remove them
        (settings.source / "Acquisti/Nested/Rina/Blue" / extra).unlink()
    open_ws(aclient, "Acquisti/Nested/Rina/Blue")
    run = export(aclient)
    assert archive(aclient, run).json()["errors"] == []
    assert not (settings.source / "Acquisti/Nested/Rina/Blue").exists()
    assert not (settings.source / "Acquisti/Nested").exists()  # left empty above the workspace root: it goes too
    assert (settings.source / "Acquisti").is_dir()  # the top-level folder always stays


def test_cleanup_archives_into_the_only_root_without_any_setting(aclient, library, arch):
    open_ws(aclient)
    run = export(aclient, ["Night"])
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()["archive"]
    assert pv["configured"] is True and pv["allowed"] is True and pv["archive_dir"] == str(arch)
    rep = archive(aclient, run).json()
    assert rep["moved"] and rep["moved"][0]["to"].startswith(str(arch))
