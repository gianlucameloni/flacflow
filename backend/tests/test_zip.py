"""ZIP archives as workspace sources (DESIGN 13.2)."""

from __future__ import annotations

import shutil
import stat
import threading
import time
import zipfile
from pathlib import Path

import pytest
from conftest import jpeg_bytes, wait_loaded
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_archive import archive, set_archive
from test_cleanup import album_id, do_cleanup, export
from test_export import plan, run_export
from test_integrity import corrupt_audio, wait_integrity

from flacflow.core import sources, zipimport
from flacflow.core.paths import folder_name, logical_rel, parent_rel, split_zip_rel
from flacflow.db.models import ArchiveMove, HistoryFile, Track, Workspace
from flacflow.main import create_app
from flacflow.settings import Settings

ZIP_REL = "Acquisti/Bandcamp/Artist - Night.zip"


def tags(album: str, n: int, disc: int | None = None, artist: str = "Yuki") -> list[tuple[str, str]]:
    t = [("ARTIST", artist), ("ALBUM", album), ("TITLE", f"{album}{n}"), ("TRACKNUMBER", f"{n}/2")]
    return t + ([("DISCNUMBER", str(disc))] if disc else [])


@pytest.fixture
def mkzip(settings: Settings, make_flac, tmp_path: Path):
    """Build a ZIP in the source: ``members`` maps inner names to a flac tag list / bytes."""

    def _mk(rel: str, members: dict[str, object], extra=None) -> Path:
        dest = settings.source / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED) as zf:
            for name, spec in members.items():
                if isinstance(spec, list):
                    f = make_flac(tmp_path / "scratch" / name.replace("/", "_"), spec)
                    zf.write(f, name)
                else:
                    zf.writestr(name, spec)  # type: ignore[arg-type]
            if extra:
                extra(zf)
        return dest

    return _mk


@pytest.fixture
def bandcamp(mkzip) -> Path:
    return mkzip(
        ZIP_REL,
        {
            "Night/01 a.flac": tags("Night", 1),
            "Night/02 b.flac": tags("Night", 2),
            "Night/cover.jpg": jpeg_bytes(),
            "Night/booklet.pdf": b"%PDF",
            "Night/notes.exe": b"MZ",
            "__MACOSX/Night/._cover.jpg": b"junk",
        },
    )


def open_zip(client: TestClient, rel: str = ZIP_REL, expect: int = 202):
    r = client.post("/api/workspace/open", json={"path": rel})
    assert r.status_code == expect, r.text
    return r if expect != 202 else wait_loaded(client)


def staging_dirs(settings: Settings) -> list[Path]:
    d = settings.staging_dir
    return sorted(p for p in d.iterdir()) if d.is_dir() else []


# ------------------------------------------------------------------ paths and browser


def test_zip_notation_helpers():
    assert split_zip_rel("A/x.zip!Alb/01.flac") == ("A/x.zip", "Alb/01.flac")
    assert split_zip_rel("A/x.zip!") == ("A/x.zip", "")
    assert split_zip_rel("A/Alb/01.flac") is None
    assert logical_rel("A/x.zip!Alb/01.flac") == "Alb/01.flac"
    assert folder_name("A/x.zip!Alb/CD1") == "CD1" and folder_name("A/x.zip!") == "x"
    assert folder_name("A/Alb") == "Alb"
    assert parent_rel("A/x.zip!01.flac") == "A/x.zip!" and parent_rel("A/x.zip!Alb/01.flac") == "A/x.zip!Alb"


def test_bang_is_never_resolved_against_source(settings):
    from flacflow.core.paths import UnsafePathError

    (settings.source / "x.zip!Alb").mkdir()  # a real folder with that name must not be reachable
    with pytest.raises(UnsafePathError):
        sources.resolve_source(settings, "x.zip!Alb")


def test_browse_lists_zip_with_count_and_size(client, bandcamp, settings):
    ents = {e["name"]: e for e in client.get("/api/browse", params={"path": "Acquisti/Bandcamp"}).json()["entries"]}
    z = ents["Artist - Night.zip"]
    assert z["kind"] == "zip" and z["flac_count"] == 2 and z["size"] > 0 and "exported" not in z
    assert z["path"] == ZIP_REL and z["error"] is None
    top = {e["name"]: e for e in client.get("/api/browse", params={"path": "Acquisti"}).json()["entries"]}
    assert top["Bandcamp"]["kind"] == "folder"


def test_browse_broken_zip_is_listed_with_error(client, settings):
    (settings.source / "bad.zip").write_bytes(b"not a zip")
    e = next(e for e in client.get("/api/browse").json()["entries"] if e["name"] == "bad.zip")
    assert e["kind"] == "zip" and e["error"] and e["flac_count"] == 0


# ------------------------------------------------------------------ open


def test_open_valid_zip(client, bandcamp, settings):
    ws = open_zip(client)
    assert ws["status"] == "loaded" and ws["source_kind"] == "zip" and ws["root_rel"] == ZIP_REL
    assert ws["album_count"] == 1 and ws["track_count"] == 2
    tr = client.get(f"/api/albums/{album_id(client, 'Night')}/tracks").json()["tracks"]
    assert [t["rel_path"] for t in tr] == [f"{ZIP_REL}!Night/01 a.flac", f"{ZIP_REL}!Night/02 b.flac"]
    assert [t["filename"] for t in tr] == ["01 a.flac", "02 b.flac"]
    (stg,) = staging_dirs(settings)
    names = {p.relative_to(stg).as_posix() for p in stg.rglob("*") if p.is_file()}
    assert names == {".flacflow-staging", "Night/01 a.flac", "Night/02 b.flac", "Night/cover.jpg", "Night/booklet.pdf"}
    with Session(client.app.state.engine) as s:
        w = s.exec(select(Workspace)).one()
        st = bandcamp.stat()
        assert (w.zip_size, w.zip_mtime_ns) == (st.st_size, st.st_mtime_ns) and w.staging_dir == str(stg)
        al = s.exec(select(Track)).first()
        assert al is not None
    albums = client.get("/api/albums").json()
    assert albums[0]["folder_rel"] == f"{ZIP_REL}!Night" and albums[0]["folder_name"] == "Night"
    assert client.get(f"/api/albums/{albums[0]['id']}/cover").status_code == 200  # the cover.jpg (zip member)


def test_nested_multidisc_zip(client, mkzip):
    mkzip(
        "Box.zip",
        {
            "Artist/Live/CD1/01.flac": tags("Live", 1, artist="Q"),
            "Artist/Live/CD1/02.flac": tags("Live", 2, artist="Q"),
            "Artist/Live/CD2/01.flac": tags("Live", 1, artist="Q"),
        },
    )
    ws = open_zip(client, "Box.zip")
    assert ws["album_count"] == 1 and ws["track_count"] == 3
    a = client.get("/api/albums").json()[0]
    assert a["folder_rel"] == "Box.zip!Artist/Live" and a["disc_count"] == 2


def test_flac_at_zip_root(client, mkzip):
    mkzip("Flat.zip", {"01.flac": tags("Flat", 1)})
    open_zip(client, "Flat.zip")
    a = client.get("/api/albums").json()[0]
    assert a["folder_rel"] == "Flat.zip!" and a["folder_name"] == "Flat"
    tr = client.get(f"/api/albums/{a['id']}/tracks").json()["tracks"]
    assert tr[0]["rel_path"] == "Flat.zip!01.flac"


@pytest.mark.parametrize(
    "bad",
    ["../evil.flac", "/abs/evil.flac", "C:\\evil.flac", "a\\..\\..\\evil.flac", "ok/../../evil.flac" ],
)
def test_zip_slip_rejected(client, settings, mkzip, bad):
    mkzip("slip.zip", {"ok/01.flac": tags("A", 1), bad: b"x"})
    r = open_zip(client, "slip.zip", expect=422)
    assert "ZIP" in r.json()["detail"]
    assert client.get("/api/workspace").json()["status"] == "empty"
    assert staging_dirs(settings) == []
    assert not (settings.source.parent / "evil.flac").exists()


def test_symlink_entries_skipped_with_warning(client, settings, mkzip):
    def add_link(zf: zipfile.ZipFile) -> None:
        info = zipfile.ZipInfo("A/link.flac")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")

    mkzip("L.zip", {"A/01.flac": tags("A", 1)}, extra=add_link)
    ws = open_zip(client, "L.zip")
    assert ws["track_count"] == 1 and any("simbolic" in w for w in ws["warnings"])
    (stg,) = staging_dirs(settings)
    assert not (stg / "A" / "link.flac").exists() and not any(p.is_symlink() for p in stg.rglob("*"))


def test_encrypted_zip_refused(client, mkzip):
    def enc(zf: zipfile.ZipFile) -> None:
        zf.writestr("A/02.flac", b"secret")
        zf.filelist[-1].flag_bits |= 0x1

    mkzip("E.zip", {"A/01.flac": tags("A", 1)}, extra=enc)
    r = open_zip(client, "E.zip", expect=422)
    assert "password" in r.json()["detail"].lower() or "cifrat" in r.json()["detail"]


def test_not_a_zip_and_no_flac(client, settings, mkzip):
    (settings.source / "bad.zip").write_bytes(b"nope")
    assert "non valido" in open_zip(client, "bad.zip", expect=422).json()["detail"]
    mkzip("none.zip", {"readme.txt": b"hi"})
    assert "FLAC" in open_zip(client, "none.zip", expect=422).json()["detail"]


def test_limits_entries_total_size_and_ratio(tmp_path, settings, mkzip):
    mkzip("A.zip", {f"d/{i}.flac": tags("A", 1) for i in range(1)} | {f"d/f{i}.txt": b"x" for i in range(5)})
    p = settings.source / "A.zip"
    few = settings.model_copy(update={"zip_max_entries": 3})
    with pytest.raises(zipimport.ZipImportError, match="troppi"):
        zipimport.inspect_zip(p, few)
    small = settings.model_copy(update={"zip_max_bytes": 100})
    with pytest.raises(zipimport.ZipImportError, match="troppo grande"):
        zipimport.inspect_zip(p, small)
    # decompression bomb: 40 MiB of zeros deflated is ~40 KiB
    bomb = settings.source / "bomb.zip"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("a/01.flac", b"\0" * (40 * 1024 * 1024))
    with pytest.raises(zipimport.ZipImportError, match="compressione"):
        zipimport.inspect_zip(bomb, settings)
    ok = settings.model_copy(update={"zip_max_ratio": 100000})
    assert zipimport.inspect_zip(bomb, ok).flac_count == 1


def test_bomb_refused_through_api(client, settings):
    with zipfile.ZipFile(settings.source / "bomb.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("a/01.flac", b"\0" * (40 * 1024 * 1024))
    open_zip(client, "bomb.zip", expect=422)
    assert staging_dirs(settings) == []


def test_free_space_checked_before_extracting(client, bandcamp, settings, monkeypatch):
    class Usage:
        total = used = 0
        free = 1000

    monkeypatch.setattr(zipimport.shutil, "disk_usage", lambda _p: Usage())
    r = open_zip(client, expect=422)
    assert "Spazio insufficiente" in r.json()["detail"]
    assert client.get("/api/workspace").json()["status"] == "empty" and staging_dirs(settings) == []


def test_staging_overlapping_source_refused(tmp_path, bandcamp, settings):
    bad = settings.model_copy(update={"staging": settings.source / "stg"})
    with pytest.raises(zipimport.ZipImportError, match="STAGING"):
        zipimport.check_staging_location(bad)


def test_corrupt_member_fails_extraction_and_cleans_up(client, settings, mkzip):
    p = mkzip("C.zip", {"A/01.flac": tags("A", 1)})
    data = bytearray(p.read_bytes())
    data[60] ^= 0xFF  # inside the stored member: CRC mismatch
    p.write_bytes(bytes(data))
    client.post("/api/workspace/open", json={"path": "C.zip"})
    ws = wait_loaded(client)
    assert ws["status"] == "error" and "ZIP" in ws["error"]
    assert staging_dirs(settings) == []  # partial extraction removed
    assert client.delete("/api/workspace").status_code == 204


def test_cancel_removes_partial_staging(client, bandcamp, settings, monkeypatch):
    started = threading.Event()

    def slow(zip_path, plan_, staging, cancelled, on_progress=None):
        (staging / "partial.flac").write_bytes(b"x")
        started.set()
        while not cancelled():
            time.sleep(0.01)
        raise zipimport.ZipCancelled

    monkeypatch.setattr(zipimport, "extract", slow)
    assert client.post("/api/workspace/open", json={"path": ZIP_REL}).status_code == 202
    assert started.wait(5)
    ws = client.get("/api/workspace").json()
    assert ws["status"] == "loading" and ws["progress"]["stage"] == "extracting"
    assert staging_dirs(settings) != []
    assert client.delete("/api/workspace").status_code == 204
    assert staging_dirs(settings) == []
    assert client.get("/api/workspace").json()["status"] == "empty"


def test_extraction_progress_reported(client, bandcamp):
    client.post("/api/workspace/open", json={"path": ZIP_REL})
    wait_loaded(client)
    # (the bytes progress is exercised by the extract unit below)


def test_extract_reports_bytes(bandcamp, settings, tmp_path):
    plan_ = zipimport.inspect_zip(bandcamp, settings)
    seen: list[tuple[int, int]] = []
    dest = tmp_path / "out"
    dest.mkdir()
    zipimport.extract(bandcamp, plan_, dest, lambda: False, lambda d, t: seen.append((d, t)))
    assert seen and seen[-1] == (plan_.total_bytes, plan_.total_bytes)


def test_close_removes_staging(client, bandcamp, settings):
    open_zip(client)
    assert len(staging_dirs(settings)) == 1
    assert client.delete("/api/workspace").status_code == 204
    assert staging_dirs(settings) == []
    assert bandcamp.is_file()  # the ZIP is untouched


# ------------------------------------------------------------------ pipeline: identity and stat checks


def test_zip_is_never_modified_by_opening_and_exporting(client, bandcamp, settings):
    before = bandcamp.read_bytes(), bandcamp.stat().st_mtime_ns
    open_zip(client)
    run = export(client)
    assert run["status"] != "running"
    assert (bandcamp.read_bytes(), bandcamp.stat().st_mtime_ns) == before


def test_history_records_zip_notation(client, bandcamp, settings):
    open_zip(client)
    export(client)
    with Session(client.app.state.engine) as s:
        rels = {h.src_rel for h in s.exec(select(HistoryFile).where(HistoryFile.kind == "track")).all()}
        folders = {h.album_folder_rel for h in s.exec(select(HistoryFile).where(HistoryFile.kind == "track")).all()}
    assert rels == {f"{ZIP_REL}!Night/01 a.flac", f"{ZIP_REL}!Night/02 b.flac"}
    assert folders == {f"{ZIP_REL}!Night"}
    assert "exported" not in client.get("/api/albums").json()[0]  # DESIGN 14.2: no "already exported"


def test_export_detects_modified_zip(client, bandcamp, settings):
    open_zip(client)
    st = bandcamp.stat()
    import os

    os.utime(bandcamp, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    pl = plan(client, ("flac",))
    assert not pl["ok"]
    assert any("ZIP sorgente è cambiato" in e for i in pl["items"] for e in i["errors"])


def test_export_detects_modified_staging_file(client, bandcamp, settings):
    open_zip(client)
    (stg,) = staging_dirs(settings)
    f = stg / "Night" / "01 a.flac"
    f.write_bytes(f.read_bytes() + b"\0")
    pl = plan(client, ("flac",))
    assert not pl["ok"] and "cambiato" in str(pl)


def test_integrity_runs_on_staging_copies(client, settings, mkzip, make_flac, tmp_path):
    good = make_flac(tmp_path / "g.flac", tags("A", 1))
    bad = make_flac(tmp_path / "b.flac", tags("A", 2))
    corrupt_audio(bad)
    mkzip("I.zip", {"A/01.flac": good.read_bytes(), "A/02.flac": bad.read_bytes()})
    open_zip(client, "I.zip")
    st = wait_integrity(client)
    assert st["summary"]["ok"] == 1 and st["summary"]["corrupt"] == 1


def test_spectrogram_and_covers_use_staging(client, bandcamp, settings):
    open_zip(client)
    a = client.get("/api/albums").json()[0]
    imgs = client.get(f"/api/albums/{a['id']}/images")
    assert imgs.status_code == 200 and [i["name"] for i in imgs.json()] == ["cover.jpg"]
    assert imgs.json()[0]["path"] == f"{ZIP_REL}!Night/cover.jpg"


# ------------------------------------------------------------------ cleanup


@pytest.fixture
def asettings(settings: Settings, tmp_path: Path) -> Settings:
    return Settings(
        source=settings.source, export_flac=settings.export_flac, export_mp3=settings.export_mp3,
        config=settings.config, archive_roots=str(tmp_path / "archive"),
    )


@pytest.fixture
def aclient(asettings: Settings):
    with TestClient(create_app(asettings)) as c:
        yield c


def test_cleanup_keep_zip_untouched_staging_removed(client, bandcamp, settings):
    open_zip(client)
    before = bandcamp.read_bytes()
    run = export(client)
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["zip"]["rel"] == ZIP_REL and pv["zip"]["reason"] is None and pv["zip"]["inner_files"] == 6
    r = do_cleanup(client, run, "keep")
    assert r.status_code == 200 and r.json()["workspace_closed"] is True
    assert bandcamp.read_bytes() == before and staging_dirs(settings) == []


def test_cleanup_delete_zip_confirms_one_plus_inner(client, bandcamp, settings):
    open_zip(client)
    run = export(client)
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == [ZIP_REL] and pv["file_count"] == 7 and pv["delete_allowed"]
    assert do_cleanup(client, run, "delete", 2).status_code == 400
    assert bandcamp.is_file()
    r = do_cleanup(client, run, "delete", 7)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == [ZIP_REL]
    assert not bandcamp.exists() and (settings.source / "Acquisti/Bandcamp").is_dir()
    assert staging_dirs(settings) == []
    assert client.get("/api/workspace").json()["status"] == "empty"


def test_hidden_zip_audio_blocks_deletion_but_can_be_archived(aclient, asettings, mkzip, tmp_path):
    hidden = "Night/.draft/01.flac"
    zp = mkzip("Draft.zip", {"Night/01.flac": tags("Night", 1), hidden: tags("Night", 2)})
    original = zp.read_bytes()
    arch = tmp_path / "archive"
    set_archive(aclient, str(arch))
    open_zip(aclient, "Draft.zip")
    run = export(aclient)
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert not pv["delete_allowed"] and hidden in pv["zip"]["reason"]
    assert do_cleanup(aclient, run, "delete", 3).status_code == 400
    assert zp.read_bytes() == original and pv["archive"]["allowed"]
    assert archive(aclient, run).status_code == 200
    assert (arch / "Draft.zip").read_bytes() == original


def test_cleanup_archive_zip(aclient, bandcamp, asettings, tmp_path):
    arch = tmp_path / "archive"
    set_archive(aclient, str(arch / "Originali"))
    open_zip(aclient)
    original = bandcamp.read_bytes()
    run = export(aclient)
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    mv = pv["archive"]["moves"]
    # the ZIP's path is kept from the source root by default (DESIGN 18.6)
    assert mv == [{"from": ZIP_REL, "to": str(arch / "Originali" / ZIP_REL), "kind": "zip"}]
    r = archive(aclient, run)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["errors"] == [] and rep["moved"][0]["from"] == ZIP_REL
    assert (arch / "Originali" / ZIP_REL).read_bytes() == original
    assert not bandcamp.exists() and staging_dirs(asettings) == []
    with Session(aclient.app.state.engine) as s:
        m = s.exec(select(ArchiveMove)).one()
        assert (m.src_rel, m.archive_rel, m.is_dir) == (ZIP_REL, ZIP_REL, False)
        assert m.workspace_rel == ZIP_REL and m.history_run_id is not None
    h = aclient.get("/api/export-history").json()
    assert h["archive"][0]["from"] == ZIP_REL


def test_copy_archive_zip_keeps_original_and_clears_staging(aclient, bandcamp, asettings, tmp_path):
    from conftest import cleanup_post

    arch = tmp_path / "archive"
    set_archive(aclient, str(arch))
    open_zip(aclient)
    original = bandcamp.read_bytes()
    run = export(aclient)
    url = f"/api/export/runs/{run['id']}/cleanup"
    preview = aclient.post(f"{url}/archive-preview", json={"copy_only": True}).json()
    assert preview["copy_only"] is True
    result = cleanup_post(aclient, url, json={
        "mode": "archive", "archive": {"token": preview["token"], "copy_only": True},
    })
    assert result.status_code == 200, result.text
    report = result.json()
    assert report["errors"] == [] and report["workspace_closed"]
    assert report["copied"][0]["kind"] == "zip"
    assert bandcamp.read_bytes() == (arch / ZIP_REL).read_bytes() == original
    assert not bandcamp.samefile(arch / ZIP_REL)
    assert staging_dirs(asettings) == []
    assert aclient.get("/api/export-history").json()["archive"][0]["copy_only"] is True


def test_archive_name_collision_gets_suffix(aclient, bandcamp, tmp_path):
    arch = tmp_path / "archive"
    set_archive(aclient, str(arch))
    existing = arch / ZIP_REL
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_bytes(b"other")
    open_zip(aclient)
    run = export(aclient)
    assert archive(aclient, run).status_code == 200
    renamed = existing.with_name(existing.stem + " (2).zip")
    assert renamed.is_file() and existing.read_bytes() == b"other"


def two_album_zip(mkzip):
    return mkzip(
        "Two.zip",
        {
            "A/01.flac": tags("Alpha", 1), "A/02.flac": tags("Alpha", 2),
            "B/01.flac": tags("Beta", 1), "B/02.flac": tags("Beta", 2),
        },
    )


@pytest.mark.parametrize("skip_existing", [False, True])
def test_zip_is_indivisible_all_or_nothing(aclient, mkzip, tmp_path, asettings, skip_existing):
    zp = two_album_zip(mkzip)
    set_archive(aclient, str(tmp_path / "archive"))
    open_zip(aclient, "Two.zip")
    run = export(aclient, ["Alpha"])
    if skip_existing:
        repeat = plan(aclient, ("flac",), [album_id(aclient, "Alpha")])
        run = run_export(aclient, repeat, conflict="skip")
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["zip"]["eligible"] == 1 and pv["zip"]["albums"] == 2 and "indivisibile" in pv["zip"]["reason"]
    assert pv["delete_allowed"] is False and pv["archive"]["allowed"] is False and pv["archive"]["moves"] == []
    assert do_cleanup(aclient, run, "delete", 1).status_code == 400
    assert archive(aclient, run).status_code == 400
    assert zp.is_file()
    # keep is always possible: the exported album is forgotten, the other keeps working
    r = do_cleanup(aclient, run, "keep")
    assert r.status_code == 200 and r.json()["workspace_closed"] is False
    assert [a["name"] for a in aclient.get("/api/albums").json()] == ["Beta"]
    prior_copy = next(asettings.export_flac.rglob("*.flac"))
    run2 = export(aclient, ["Beta"])
    pv2 = aclient.get(f"/api/export/runs/{run2['id']}/cleanup").json()
    assert pv2["zip"]["reason"] is None and pv2["delete_allowed"]
    prior_copy.unlink()
    changed = aclient.get(f"/api/export/runs/{run2['id']}/cleanup").json()
    assert not changed["delete_allowed"] and str(prior_copy) in changed["zip"]["reason"]
    assert do_cleanup(aclient, run2, "delete", pv2["file_count"]).status_code == 400
    assert do_cleanup(aclient, run2, "keep").json()["workspace_closed"] is True
    assert zp.is_file()


def test_keep_partial_leaves_staging_until_close(client, mkzip, settings):
    two_album_zip(mkzip)
    open_zip(client, "Two.zip")
    run = export(client, ["Alpha"])
    do_cleanup(client, run, "keep")
    assert len(staging_dirs(settings)) == 1  # Beta still needs its extracted files
    client.delete("/api/workspace")
    assert staging_dirs(settings) == []


def test_cleanup_refused_when_zip_modified_after_opening(aclient, bandcamp, tmp_path):
    import os

    set_archive(aclient, str(tmp_path / "archive"))
    open_zip(aclient)
    run = export(aclient)
    st = bandcamp.stat()
    os.utime(bandcamp, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    pv = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert "cambiato" in pv["zip"]["reason"] and not pv["delete_allowed"]
    assert do_cleanup(aclient, run, "delete", 7).status_code == 400
    assert archive(aclient, run).status_code == 400 and bandcamp.is_file()


def test_forced_corrupt_album_cannot_delete_zip(client, bandcamp, settings):
    """A zip holding forced (corrupt) tracks may only be kept or archived, like a folder."""
    open_zip(client)
    run = export(client)
    from flacflow.db.models import ExportItem

    with Session(client.app.state.engine) as s:
        for it in s.exec(select(ExportItem).where(ExportItem.kind == "track")).all():
            it.forced = True
            s.add(it)
        s.commit()
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["delete_allowed"] is False


# ------------------------------------------------------------------ startup: orphans and recovery


def make_orphan(settings: Settings, name: str, marker: bool = True) -> Path:
    d = settings.staging_dir / name
    (d / "x").mkdir(parents=True)
    (d / "x" / "a.flac").write_bytes(b"x")
    if marker:
        (d / zipimport.MARKER).write_text("x")
    return d


def test_orphan_staging_purged_on_startup(settings):
    settings.staging_dir.mkdir(parents=True)
    orphan = make_orphan(settings, "7-0123456789ab")
    unmarked = make_orphan(settings, "8-0123456789ab", marker=False)  # not ours: never touched
    other = make_orphan(settings, "photos")  # name does not look like staging: never touched
    with TestClient(create_app(settings)):
        pass
    assert not orphan.exists() and unmarked.exists() and other.exists()


def test_restart_keeps_referenced_staging_and_workspace_works(bandcamp, settings):
    with TestClient(create_app(settings)) as c:
        open_zip(c)
        (stg,) = staging_dirs(settings)
        orphan = make_orphan(settings, "999-aaaaaaaaaaaa")
    with TestClient(create_app(settings)) as c2:
        ws = c2.get("/api/workspace").json()
        assert ws["status"] == "loaded" and ws["source_kind"] == "zip"
        assert stg.is_dir() and not orphan.exists()
        pl = plan(c2, ("flac",))  # the staging copies are found again after the restart
        assert pl["ok"]
        run_export(c2, pl)


def test_restart_with_missing_staging_is_an_error(bandcamp, settings):
    with TestClient(create_app(settings)) as c:
        open_zip(c)
        (stg,) = staging_dirs(settings)
    shutil.rmtree(stg)
    with TestClient(create_app(settings)) as c2:
        ws = c2.get("/api/workspace").json()
        assert ws["status"] == "error" and ws["error"] == "Staging mancante: riapri lo ZIP"
        assert c2.delete("/api/workspace").status_code == 204
        open_zip(c2)  # reopening works


def test_restart_during_extraction_cleans_staging(bandcamp, settings, monkeypatch):
    started = threading.Event()

    def stuck(zip_path, plan_, staging, cancelled, on_progress=None):
        (staging / "partial.flac").write_bytes(b"x")
        started.set()
        time.sleep(30)

    monkeypatch.setattr(zipimport, "extract", stuck)
    with TestClient(create_app(settings)) as c:
        c.post("/api/workspace/open", json={"path": ZIP_REL})
        assert started.wait(5)
        # simulate a crash: the thread never finishes; the DB row stays in 'loading'
        c.app.state.manager._cancel.set()
    monkeypatch.undo()
    with TestClient(create_app(settings)) as c2:
        ws = c2.get("/api/workspace").json()
        assert ws["status"] == "error" and "interrotto" in ws["error"]
        assert staging_dirs(settings) == []




def test_suspended_zip_keeps_staging(client, bandcamp, settings):
    key = open_zip(client)["id"]
    assert client.post(f"/api/workspace/{key}/suspend").status_code == 204
    saved = client.get("/api/suspended").json()[0]
    client.app.state.manager.recover()
    assert len(staging_dirs(settings)) == 1
    assert client.post(f"/api/suspended/{key}/resume", params={"saved": saved["saved"]}).status_code == 204
    aid = album_id(client, "Night")
    assert client.get(f"/api/albums/{aid}/cover").status_code == 200


def test_append_and_rebuild_two_zips(client, settings, library, bandcamp, mkzip):
    from test_history import set_date

    mkzip("Other.zip", {"Night/01 a.flac": tags("Another", 1)})
    key = open_zip(client)["id"]
    set_date(client, "Night", "2005")
    url = f"/api/workspace/{key}/append"
    for path in ["Other.zip", "Acquisti/Nested/Rina/Blue"]:
        r = client.post(url, json={"path": path})
        assert r.status_code == 204, r.text
    assert client.post(url, json={"path": "Other.zip"}).status_code == 422
    assert len(client.get("/api/albums").json()) == 3
    assert client.post(f"/api/workspace/{key}/suspend").status_code == 204
    saved = client.get("/api/suspended").json()[0]
    assert saved["archives"] == 2
    assert client.post(f"/api/suspended/{key}/release", params={"saved": saved["saved"]}).status_code == 204
    assert not staging_dirs(settings)
    saved = client.get("/api/suspended").json()[0]
    result = client.post(f"/api/suspended/{key}/resume", params={"saved": saved["saved"]})
    assert result.status_code == 204, result.text
    assert len(staging_dirs(settings)) == 2
    assert client.get("/api/workspace").json()["can_undo"]
    assert client.post("/api/workspace/undo").is_success
    assert len(client.get("/api/albums").json()) == 3
    assert plan(client, ("flac",), [album_id(client, "Another")])["ok"]
    assert client.delete("/api/workspace?discard=true").is_success
    assert not staging_dirs(settings)


def test_changed_zip_does_not_destroy_saved_session(client, settings, bandcamp):
    key = open_zip(client)["id"]
    assert client.post(f"/api/workspace/{key}/suspend").status_code == 204
    saved = client.get("/api/suspended").json()[0]
    params = {"saved": saved["saved"]}
    original = bandcamp.read_bytes()
    bandcamp.write_bytes(b"other")
    assert client.post(f"/api/suspended/{key}/release", params=params).status_code == 409
    assert staging_dirs(settings)
    bandcamp.write_bytes(original)
    assert client.post(f"/api/suspended/{key}/release", params=params).status_code == 204
    saved = client.get("/api/suspended").json()[0]
    bandcamp.write_bytes(b"other")
    assert client.post(f"/api/suspended/{key}/resume", params={"saved": saved["saved"]}).status_code == 409
    assert not staging_dirs(settings)
    assert client.get("/api/suspended").json()[0]["id"] == key


@pytest.mark.parametrize("mixed", [False, True])
@pytest.mark.parametrize("released", [False, True])
def test_relink_moved_zip(client, settings, library, bandcamp, mixed, released):
    from test_history import set_date

    key = open_zip(client)["id"]
    set_date(client, "Night", "2005")
    if mixed:
        assert client.post(f"/api/workspace/{key}/append", json={"path": "Acquisti/Nested/Rina/Blue"}).is_success
    prefs = {"view": "tracks", "profileId": 2, "destinations": {"mp3": True}}
    assert client.post(f"/api/workspace/{key}/suspend", json=prefs).is_success
    url = f"/api/suspended/{key}"
    saved = client.get("/api/suspended").json()[0]
    assert saved["preferences"] == prefs and saved["zip_bytes"] > 0
    if released:
        assert client.post(url + "/release", params={"saved": saved["saved"]}).is_success
        saved = client.get("/api/suspended").json()[0]
    params = {"archive": ZIP_REL, "saved": saved["saved"]}
    new = settings.source / "new.zip"
    new.write_bytes(b"other")
    for path in ["new.zip", "../new.zip", "/new.zip"]:
        assert client.post(url + "/relink", params=params, json={"path": path}).status_code == 409
    new.write_bytes(bandcamp.read_bytes())
    bandcamp.unlink()
    assert client.post(url + "/relink", params=params, json={"path": "new.zip"}).status_code == 204
    assert client.post(url + "/resume", params=params).status_code == 409
    saved = client.get("/api/suspended").json()[0]
    assert saved["archive_paths"] == ["new.zip"]
    assert client.post(url + "/resume", params={"saved": saved["saved"]}).is_success
    assert client.post("/api/workspace/undo").is_success
    assert plan(client, ("flac",), [album_id(client, "Night")])["ok"]
    with Session(client.app.state.engine) as session:
        assert any(t.rel_path.startswith("new.zip!") for t in session.exec(select(Track)))


def test_mixed_delete_only_complete_archive_and_exported_folder(client, settings, library, bandcamp, mkzip):
    partial = mkzip("Other.zip", {"One/01.flac": tags("First", 1), "Two/02.flac": tags("Second", 2)})
    key = open_zip(client)["id"]
    for path in ["Other.zip", "Acquisti/Nested/Rina/Blue"]:
        assert client.post(f"/api/workspace/{key}/append", json={"path": path}).is_success
    run = export(client, ["Blue", "Night", "First"])
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert ZIP_REL in pv["whole_folders"] and "Other.zip" not in pv["whole_folders"]
    assert pv["blocked"] and pv["file_count"] > 7
    assert do_cleanup(client, run, "delete", pv["file_count"] - 1).status_code == 400
    assert bandcamp.is_file() and partial.is_file()
    result = do_cleanup(client, run, "delete", pv["file_count"])
    assert result.status_code == 200, result.text
    assert not bandcamp.exists() and partial.is_file()
    assert len(staging_dirs(settings)) == 1
    assert len(client.get("/api/albums").json()) == 2


def test_mixed_archive_two_zips_independently(aclient, bandcamp, asettings, tmp_path, mkzip):
    arch = tmp_path / "archive" / "Originali"
    set_archive(aclient, str(arch))
    another = mkzip("Other.zip", {"Night/01 a.flac": tags("Another", 1)})
    key = open_zip(aclient)["id"]
    assert aclient.post(f"/api/workspace/{key}/append", json={"path": "Other.zip"}).is_success
    run = export(aclient)
    another.write_bytes(b"changed")
    preview = aclient.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert [m["from"] for m in preview["archive"]["moves"]] == [ZIP_REL]
    r = archive(aclient, run)
    assert r.status_code == 200, r.text
    assert (arch / ZIP_REL).exists() and not bandcamp.exists()
    assert another.read_bytes() == b"changed"


def test_mixed_cue_conversion_and_zip_stages(client, settings, bandcamp, make_flac):
    import srcfmt
    from test_cue_import import SHEET

    image = make_flac(settings.source / "Disc" / "image.flac")
    sheet = image.parent / "album.cue"
    sheet.write_text(SHEET)
    key = open_zip(client)["id"]
    for folder in ["A", "B"]:
        srcfmt.make_wav(settings.source / folder / "test.wav", tags={"album": folder, "artist": "Yuki", "title": folder})
    for path in ["A", "Disc/album.cue", "B"]:
        result = client.post(f"/api/workspace/{key}/append", json={"path": path})
        assert result.status_code == 204, result.text
    for folder in ["A", "B"]:
        assert sources.resolve_source(settings, folder + "/test.wav").suffix == ".flac"
    assert client.post(f"/api/workspace/{key}/suspend").is_success
    saved = client.get("/api/suspended").json()[0]
    assert saved["archive_paths"] == [ZIP_REL]
    assert client.post(f"/api/suspended/{key}/release", params={"saved": saved["saved"]}).is_success
    client.app.state.manager.recover()
    saved = client.get("/api/suspended").json()[0]
    assert client.post(f"/api/suspended/{key}/resume", params={"saved": saved["saved"]}).is_success
    assert len(client.get("/api/albums").json()) == 4
    run = export(client, ["Test Album", "Night"])
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == [ZIP_REL]
    assert do_cleanup(client, run, "delete", pv["file_count"]).status_code == 200
    assert sheet.exists() and image.exists() and not bandcamp.exists()
    assert client.delete("/api/workspace?discard=true").is_success
    assert not staging_dirs(settings)


def test_failed_conversion_keeps_previous_stage(client, settings):
    import srcfmt
    from test_cleanup import open_ws

    srcfmt.make_wav(settings.source / "A" / "test.wav", tags={"album": "A", "artist": "Yuki", "title": "A"})
    open_ws(client, "A")
    bad = settings.source / "B"
    bad.mkdir()
    (bad / "test.wav").write_bytes(b"bad")
    key = client.get("/api/workspace").json()["id"]
    assert client.post(f"/api/workspace/{key}/append", json={"path": "B"}).status_code == 422
    assert sources.resolve_source(settings, "A/test.wav").is_file()
    assert len(client.get("/api/albums").json()) == 1
