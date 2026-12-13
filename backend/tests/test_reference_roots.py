"""Phase 15b: read-only reference roots (DESIGN 14.13)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest
from conftest import hash_tree, txt
from fastapi.testclient import TestClient
from test_cleanup import album_id, open_ws  # noqa: F401
from test_compare import lame_ref, lib, run_compare, wsc  # noqa: F401
from test_export import std_profile
from test_session_destination_folder_checks import start_check, wait_folder

from flacflow.core.export import destinations as dst
from flacflow.main import create_app
from flacflow.settings import Settings


@pytest.fixture
def ref(tmp_path: Path) -> Path:
    d = tmp_path / "reference"
    d.mkdir()
    return d


@pytest.fixture
def settings(tmp_path: Path, ref: Path) -> Settings:  # overrides conftest: with a reference root
    src = tmp_path / "source"
    src.mkdir()
    return Settings(
        source=src,
        export_flac=tmp_path / "export" / "flac",
        export_mp3=tmp_path / "export" / "mp3",
        config=tmp_path / "config",
        reference_roots=str(ref),
    )


# ------------------------------------------------------------------ settings and validation


def test_reference_roots_parsing(tmp_path: Path):
    assert Settings(reference_roots="").reference_root_paths == []
    sep = os.pathsep
    s = Settings(reference_roots=f" {tmp_path}/a {sep}{tmp_path}/b/{sep}{tmp_path}/a,{tmp_path}/c{sep}{sep}")
    assert s.reference_root_paths == [tmp_path / "a", tmp_path / "b", tmp_path / "c"]


def test_valid_reference_root_is_effective(settings: Settings, ref: Path):
    assert dst.effective_reference_roots(settings) == [ref]
    st = dst.reference_status(settings)
    assert [(s.path, s.exists, s.writable, s.error) for s in st] == [(str(ref), True, False, None)]


def test_missing_reference_root_is_ignored(tmp_path: Path):
    s = Settings(reference_roots=str(tmp_path / "nope"), source=tmp_path / "s", config=tmp_path / "c")
    assert dst.effective_reference_roots(s) == []
    assert "non esiste" in txt(dst.reference_status(s)[0].error)


def test_overlapping_roots_are_ignored_with_warning(tmp_path: Path, caplog):
    src, cfg = tmp_path / "source", tmp_path / "config"
    exp, arc, stg = tmp_path / "export", tmp_path / "archive", tmp_path / "stg"
    for d in (src, cfg, exp, arc, stg, tmp_path / "ok"):
        d.mkdir()
    (src / "sub").mkdir()
    cases = [src, src / "sub", tmp_path, cfg, exp, arc, stg, exp / "x"]
    (exp / "x").mkdir()
    link = tmp_path / "same-as-export"  # same folder under another name (identity check)
    link.symlink_to(exp)
    cases.append(link)
    s = Settings(
        source=src, config=cfg, export_roots=str(exp), archive_roots=str(arc), staging=stg,
        reference_roots=os.pathsep.join(str(c) for c in [*cases, tmp_path / "ok"]),
    )
    status = {x.path: x.error for x in dst.reference_status(s)}
    for c in cases:
        assert status[str(c)], c
    assert status[str(tmp_path / "ok")] is None
    assert dst.effective_reference_roots(s) == [tmp_path / "ok"]
    with caplog.at_level(logging.WARNING, logger="flacflow.export"):
        dst.startup_check(s)
    assert sum("ignorata" in r.message for r in caplog.records) == len(cases)


def test_config_endpoint_surfaces_reference_roots(client: TestClient, ref: Path):
    roots = client.get("/api/config").json()["reference_roots"]
    assert roots == [{"path": str(ref), "exists": True, "writable": False, "error": None, "warning": None}]


def test_no_reference_root_by_default(tmp_path: Path):
    with TestClient(create_app(Settings(source=tmp_path / "s", config=tmp_path / "c",
                                        export_roots=str(tmp_path / "e")))) as c:
        assert c.get("/api/config").json()["reference_roots"] == []
        assert c.get("/api/compare/browse", params={"scope": "reference"}).json()["entries"] == []


# ------------------------------------------------------------------ browser listing


def test_folder_browser_lists_reference_roots(client: TestClient, ref: Path, settings: Settings):
    (ref / "Album").mkdir()
    (ref / ".hidden").mkdir()
    top = client.get("/api/export/folders", params={"kind": "reference"}).json()
    assert [e["path"] for e in top["entries"]] == [str(ref)]
    sub = client.get("/api/export/folders", params={"kind": "reference", "path": str(ref)}).json()
    assert [(e["name"], e["blocked"]) for e in sub["entries"]] == [("Album", None)]
    assert sub["is_root"] and sub["blocked"] is None
    r = client.get("/api/export/folders", params={"kind": "reference", "path": str(settings.export_flac)})
    assert r.status_code == 400
    assert client.get("/api/export/folders", params={"kind": "reference", "path": f"{ref}/../x"}).status_code == 400
    # the export picker never lists them, the Verifica cartella picker lists both
    exp = client.get("/api/export/folders", params={"kind": "export"}).json()
    assert str(ref) not in [e["path"] for e in exp["entries"]]
    chk = client.get("/api/export/folders", params={"kind": "check"}).json()
    assert str(ref) in [e["path"] for e in chk["entries"]] and str(settings.export_mp3) in [e["path"] for e in chk["entries"]]
    assert client.get("/api/export/folders", params={"kind": "check", "path": str(ref / "Album")}).status_code == 200


# ------------------------------------------------------------------ write guard


def test_reference_roots_are_never_a_write_target(client: TestClient, ref: Path, settings: Settings):
    (ref / "Album").mkdir()
    before = hash_tree(ref)
    # export base paths: outside the export roots (and, as guard, in the reference one)
    p = std_profile(client)
    for base in (str(ref), str(ref / "Album")):
        body = {"name": p["name"], "flac": {**p["flac"], "base_path": base}, "mp3": p["mp3"]}
        assert client.put(f"/api/export-profiles/{p['id']}", json=body).status_code == 400
    # new folder in the export / archive pickers
    for kind in ("export", "archive"):
        r = client.post("/api/export/folders", json={"parent": str(ref), "name": "new", "kind": kind})
        assert r.status_code == 400
    # archive folder
    r = client.put("/api/settings/general", json={"archive_dir": str(ref / "Album")})
    assert r.status_code == 400
    assert hash_tree(ref) == before


def test_guard_blocks_reference_even_when_export_roots_cover_it(tmp_path: Path):
    """A reference root that sits inside nothing else is guarded; a misconfigured overlap with an
    export root makes the reference root ignored for reading while it stays write-protected."""
    exp = tmp_path / "export"
    (exp / "ref").mkdir(parents=True)
    s = Settings(source=tmp_path / "s", config=tmp_path / "c", export_roots=str(exp),
                 reference_roots=str(exp / "ref"))
    assert dst.effective_reference_roots(s) == []
    # ignored for reading, but never written (fail closed)
    assert "sola lettura" in txt(dst.Guard(s).dir_problem(exp / "ref" / "x") or "")
    ok = tmp_path / "ref"
    ok.mkdir()
    s2 = Settings(source=tmp_path / "s", config=tmp_path / "c", export_roots=str(exp),
                  reference_roots=str(ok))
    g = dst.Guard(s2)
    assert "sola lettura" in txt(g.dir_problem(ok / "x") or "")
    assert "sovrappone" in txt(g.static_problem(ok) or "")
    _, err = dst.validate_base(s2, g, str(ok / "x"), "flac")
    assert err
    # symlink / bind mount of the reference root under another name
    link = exp / "mounted-ref"
    link.symlink_to(ok)
    assert g.dir_problem(link / "x")  # (guard, identity of the ancestors)


# ------------------------------------------------------------------ compare and folder check


def test_compare_session_from_a_reference_folder(wsc: TestClient, lib: Path, ref: Path, settings: Settings):  # noqa: F811
    d = ref / "Old" / "Night"
    srcs = sorted(lib.glob("*.flac"))
    lame_ref(srcs[0], d / "01 Alpha.mp3", ["-V0", "-b", "64", "-B", "320"])
    before = hash_tree(ref)
    # origin "Riferimenti": its own browser; the export browser does not see it
    top = wsc.get("/api/compare/browse", params={"scope": "reference"}).json()
    assert [e["path"] for e in top["entries"]] == [str(ref)]
    assert str(ref) not in [e["path"] for e in wsc.get("/api/compare/browse").json()["entries"]]
    ls = wsc.get("/api/compare/browse", params={"scope": "reference", "path": str(d)}).json()
    assert [e["name"] for e in ls["entries"]] == ["01 Alpha.mp3"]
    # a path outside the scope's roots is refused
    assert wsc.get("/api/compare/browse", params={"scope": "reference", "path": str(settings.export_mp3)}).status_code == 400
    assert wsc.get("/api/compare/browse", params={"path": str(ref)}).status_code == 400
    rep = run_compare(wsc, [str(ref / "Old")])
    assert rep["summary"]["tracks"] == 1
    assert rep["items"][0]["match"]["track"]["title"] == "Alpha"
    assert hash_tree(ref) == before  # read-only
    assert wsc.get("/api/compare/session").json()["refs"][0]["display"].startswith("reference/")


def test_folder_check_accepts_a_reference_folder(client: TestClient, ref: Path, tmp_path: Path, make_flac):
    make_flac(ref / "Album" / "01 a.flac", [("TITLE", "a"), ("ARTIST", "x"), ("ALBUM", "y")])
    before = hash_tree(ref)
    assert start_check(client, ref / "Album").status_code == 202
    assert wait_folder(client)["done"] == 1
    assert client.get("/api/folder-check/report").json()["totals"]["files"] == 1
    assert hash_tree(ref) == before
    assert start_check(client, tmp_path).status_code == 400
    assert start_check(client, ref / ".." / "x").status_code == 400
