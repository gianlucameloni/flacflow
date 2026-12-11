"""Regression tests for the v1.3 review findings (restructure Guard, reference roots, BOM playlists,
automatic job order, profile deletion, workspace close lock, atomic moves, media server secrets)."""

from __future__ import annotations

import errno
import http.server
import json
import os
import re
import threading
from pathlib import Path

import pytest
from conftest import wait_until
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_provider_detection_automatic_mode import aclient, aset, bandcamp_album, enable, submit  # noqa: F401
from test_provider_detection_automatic_mode import flacs as _flacs

from flacflow.core import automatic as auto_mod
from flacflow.core import media_servers as ms
from flacflow.core import restructure as rs
from flacflow.core import template as tpl
from flacflow.core.export import destinations as dst
from flacflow.db.models import ExportProfile, MediaServer, Provider
from flacflow.settings import Settings

TPL = "{artist}/{album}/{track:02} {title}"


class Bus:
    def publish(self, *a, **k) -> None:  # noqa: ANN002, ANN003
        pass


def tags(**extra) -> list[tuple[str, str]]:
    return [("ALBUM", "Blue"), ("ARTIST", "Rina"), ("TITLE", "One"), ("TRACKNUMBER", "1"), *extra.items()]


# ------------------------------------------------------------------ 1. folder that contains protected ones


def nested_source(tmp_path: Path) -> tuple[Settings, Path]:
    export = tmp_path / "export"
    src = export / "Acquisti"
    src.mkdir(parents=True)
    s = Settings(source=src, export_flac=export / "flac", export_mp3=export / "mp3",
                 config=tmp_path / "config", export_roots=str(export))
    return s, export


def test_restructure_refuses_a_folder_containing_the_source(tmp_path: Path, make_flac):
    s, export = nested_source(tmp_path)
    make_flac(s.source / "Purchase" / "01.flac", tags())
    guard = rs.restructure_guard(s, None)
    with pytest.raises(rs.RestructureError, match="contiene"):
        rs.safe_folder(s, guard, str(export))
    # the API says no too
    with TestClient(__import__("flacflow.main", fromlist=["create_app"]).create_app(s)) as c:
        r = c.post("/api/restructure/preview", json={"path": str(export), "template": TPL})
        assert r.status_code == 400 and "contiene" in r.json()["detail"]
    assert (s.source / "Purchase" / "01.flac").exists()


def test_restructure_refuses_a_folder_containing_an_archive_root(tmp_path: Path):
    export = tmp_path / "export"
    arch = export / "archive"
    arch.mkdir(parents=True)
    (tmp_path / "source").mkdir()
    s = Settings(source=tmp_path / "source", config=tmp_path / "config", export_roots=str(export),
                 archive_roots=str(arch))
    with pytest.raises(rs.RestructureError):
        rs.safe_folder(s, rs.restructure_guard(s, None), str(export))


def guarded_tree(tmp_path: Path, make_flac) -> tuple[Settings, Path, Path, dst.Guard]:
    export = tmp_path / "export"
    root = export / "flac"
    keep = root / "Protected"
    make_flac(keep / "01.flac", tags())
    make_flac(root / "Free" / "01.flac", tags(TITLE="Two"))
    s = Settings(source=tmp_path / "source", config=tmp_path / "config", export_roots=str(export))
    guard = dst.Guard(s, extra=[("staging", keep)])
    return s, root, keep, guard


def test_scan_and_plan_skip_protected_directories(tmp_path: Path, make_flac):
    _s, root, keep, guard = guarded_tree(tmp_path, make_flac)
    inv = rs.scan_tree(root, guard=guard)
    assert all(not r.startswith("Protected") for r in inv.files) and inv.blocked == ["Protected"]
    assert any(r.startswith("Protected") for r in rs.scan_tree(root).files)
    plan = rs.build_plan(root, TPL, tpl.SanitizeConfig(), guard=guard)
    assert not any(k.startswith("Protected") for k in plan.new_path)
    assert (keep / "01.flac").exists()


def test_execute_never_moves_out_of_a_protected_directory(tmp_path: Path, make_flac):
    s, root, keep, guard = guarded_tree(tmp_path, make_flac)
    plan = rs.build_plan(root, TPL, tpl.SanitizeConfig())  # a plan made without the guard
    assert "Protected/01.flac" in plan.new_path
    mgr = rs.RestructureManager(settings=s, engine=None, bus=Bus())
    rep = mgr._execute(plan, sorted(plan.new_path), guard, threading.Event())
    assert (keep / "01.flac").exists()
    assert any(f["from"] == "Protected/01.flac" and f["status"] == "failed" for f in rep["files"])


# ------------------------------------------------------------------ 2. reference roots fail closed


def test_ignored_reference_root_keeps_its_write_protection(tmp_path: Path):
    export = tmp_path / "export"
    ref = export / "old_library"
    ref.mkdir(parents=True)
    (tmp_path / "source").mkdir()
    s = Settings(source=tmp_path / "source", export_flac=export / "flac", export_mp3=export / "mp3",
                 config=tmp_path / "config", export_roots=str(export), reference_roots=str(ref))
    assert dst.reference_status(s)[0].error  # ignored for reading (overlaps the export root)
    assert dst.effective_reference_roots(s) == []
    assert dst.Guard(s).dir_problem(ref) is not None
    assert dst.Guard(s).dir_problem(ref / "sub") is not None
    with pytest.raises(rs.RestructureError):
        rs.safe_folder(s, rs.restructure_guard(s, None), str(ref))
    # the export root itself stays usable
    assert dst.check_roots(s)[0].error is None


def test_reference_root_without_overlap_is_still_fine(tmp_path: Path):
    export, ref = tmp_path / "export", tmp_path / "ref"
    export.mkdir()
    ref.mkdir()
    (tmp_path / "source").mkdir()
    s = Settings(source=tmp_path / "source", config=tmp_path / "config", export_roots=str(export),
                 reference_roots=str(ref))
    assert dst.effective_reference_roots(s) == [ref]
    assert dst.check_roots(s)[0].error is None
    assert dst.Guard(s).dir_problem(ref) is not None
    assert dst.Guard(s).dir_problem(export / "x") is None


# ------------------------------------------------------------------ 3. BOM playlists


def test_playlist_with_bom_is_rewritten_and_keeps_the_bom():
    text = "﻿#EXTM3U\n#EXTINF:1,x\n01.flac\n"
    out, n = rs.rewrite_playlist(text, "old", "new", {"old/01.flac": "new/01 x.flac"})
    assert out == "﻿#EXTM3U\n#EXTINF:1,x\n01 x.flac\n" and n == 1
    bare, n2 = rs.rewrite_playlist("#EXTM3U\n01.flac\n", "old", "new", {"old/01.flac": "new/01 x.flac"})
    assert bare == "#EXTM3U\n01 x.flac\n" and n2 == 1


def test_move_rewritten_playlist_with_bom(tmp_path: Path):
    (tmp_path / "old").mkdir()
    src, target = tmp_path / "old" / "a.m3u8", tmp_path / "new" / "a.m3u8"
    src.write_bytes(b"\xef\xbb\xbf#EXTM3U\n01.flac\n")
    m = rs.RelatedMove("old/a.m3u8", "new/a.m3u8", "playlist", "k")
    from collections import Counter

    rs.RestructureManager._move_rewritten(tmp_path, m, src, target, {"old/01.flac": "new/01.flac"}, Counter())
    assert target.read_bytes() == b"\xef\xbb\xbf#EXTM3U\n01.flac\n" and not src.exists()


# ------------------------------------------------------------------ 4. automatic: provider before integrity


def test_automatic_does_not_run_integrity_for_a_purchase_left_alone(aclient, aset, make_flac):  # noqa: F811
    enable(aclient)
    calls: list[int] = []
    automatic = aclient.app.state.automatic
    orig = automatic.integrity.enqueue_workspace
    automatic.integrity.enqueue_workspace = lambda *a, **k: (calls.append(1), orig(*a, **k))[1]  # type: ignore[method-assign]
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Other", comment="nothing")  # not recognised
    assert submit(aclient, "Acquisti/Other") == 1  # queued; the loop then looks at it and leaves it alone
    wait_until(lambda: not automatic.is_active() and not automatic.view()["queued"], 20, 0.05, "the queue to drain")
    assert automatic.outcome("Acquisti/Other") is None
    assert calls == []


# ------------------------------------------------------------------ 5. deleting a profile used by auto mode


def test_deleting_the_auto_profile_disables_auto_and_reports_it(aclient):  # noqa: F811
    first = aclient.get("/api/export-profiles").json()[0]
    dup = aclient.post(f"/api/export-profiles/{first['id']}/duplicate").json()
    pid = {p["name"]: p["id"] for p in aclient.get("/api/providers").json()["providers"]}["Bandcamp"]
    r = aclient.patch(f"/api/providers/{pid}", json={"auto": {
        "enabled": True, "allow_warnings": False, "export_profile_id": dup["id"], "cleanup": "keep"}})
    assert r.status_code == 200
    r = aclient.delete(f"/api/export-profiles/{dup['id']}")
    assert r.status_code == 200 and r.json() == {"auto_disabled": ["Bandcamp"]}
    auto = {p["name"]: p for p in aclient.get("/api/providers").json()["providers"]}["Bandcamp"]["auto"]
    assert auto["enabled"] is False and auto["export_profile_id"] is None
    assert aclient.delete(f"/api/export-profiles/{first['id']}").status_code == 409  # the last one


def test_auto_profile_that_vanished_stops_instead_of_falling_back(aclient):  # noqa: F811
    with Session(aclient.app.state.engine) as s:
        assert auto_mod._profile_of(s, None).id == s.exec(select(ExportProfile)).first().id
        with pytest.raises(auto_mod.Stop, match="non esiste più"):
            auto_mod._profile_of(s, 9999)


# ------------------------------------------------------------------ 6. DELETE /api/workspace under the job slot


def test_close_workspace_refused_while_automatic_is_active(client: TestClient, settings: Settings, make_flac, monkeypatch):
    from conftest import wait_loaded

    make_flac(settings.source / "A" / "01.flac", tags())
    assert client.post("/api/workspace/open", json={"path": "A"}).status_code == 202
    wait_loaded(client)
    monkeypatch.setattr(client.app.state.automatic, "is_active", lambda: True)
    assert client.delete("/api/workspace?discard=true").status_code == 409
    monkeypatch.undo()
    assert client.get("/api/workspace").json()["status"] == "loaded"


def test_close_workspace_waits_for_the_job_slot(client: TestClient):
    from flacflow.core.jobslot import JOB_SLOT

    done = threading.Event()

    def call() -> None:
        client.delete("/api/workspace")
        done.set()

    with JOB_SLOT:
        t = threading.Thread(target=call, daemon=True)
        t.start()
        assert not done.wait(0.4)
    assert done.wait(10)
    t.join()


# ------------------------------------------------------------------ 7. moves: hard links, never overwrite


def test_two_hard_links_are_not_a_case_only_rename(tmp_path: Path):
    a, b = tmp_path / "a.flac", tmp_path / "b.flac"
    a.write_bytes(b"data")
    os.link(a, b)
    with pytest.raises(FileExistsError):
        rs.move_file(a, b, threading.Event())
    assert a.exists() and b.exists()


def test_case_only_rename_still_works(tmp_path: Path):
    a = tmp_path / "abc.flac"
    a.write_bytes(b"data")
    assert rs.move_file(a, tmp_path / "ABC.flac", threading.Event()) == "rename"
    assert [p.name for p in tmp_path.iterdir()] == ["ABC.flac"]


def test_move_file_is_atomic_when_the_target_appears_late(tmp_path: Path, monkeypatch):
    src, target = tmp_path / "s.flac", tmp_path / "t.flac"
    src.write_bytes(b"new")
    target.write_bytes(b"precious")
    real = os.path.lexists
    monkeypatch.setattr(rs.os.path, "lexists", lambda p: False if str(p) == str(target) else real(p))  # check lost the race
    with pytest.raises(FileExistsError):
        rs.move_file(src, target, threading.Event())
    assert target.read_bytes() == b"precious" and src.read_bytes() == b"new"


def test_move_file_without_hard_links_falls_back_to_rename(tmp_path: Path, monkeypatch):
    src, target = tmp_path / "s.flac", tmp_path / "sub" / "t.flac"
    src.write_bytes(b"x")

    def nolink(*a, **k):  # noqa: ANN002, ANN003
        raise OSError(errno.EPERM, "no hard links")

    monkeypatch.setattr(rs.os, "link", nolink)
    assert rs.move_file(src, target, threading.Event()) == "rename"
    assert target.read_bytes() == b"x" and not src.exists()


def test_copy_verify_delete_never_replaces_a_late_target(tmp_path: Path, monkeypatch):
    src, target = tmp_path / "s.flac", tmp_path / "t.flac"
    src.write_bytes(b"new")
    target.write_bytes(b"precious")
    real = os.path.lexists
    monkeypatch.setattr(rs.os.path, "lexists", lambda p: False if str(p) == str(target) else real(p))
    with pytest.raises(FileExistsError):
        rs.copy_verify_delete(src, target, threading.Event())
    assert target.read_bytes() == b"precious" and src.read_bytes() == b"new"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".flacflow-")] == []


def test_copy_verify_delete_publishes_and_removes_the_source(tmp_path: Path):
    src, target = tmp_path / "s.flac", tmp_path / "t.flac"
    src.write_bytes(b"data")
    rs.copy_verify_delete(src, target, threading.Event())
    assert target.read_bytes() == b"data" and not src.exists()
    assert [p.name for p in tmp_path.iterdir()] == ["t.flac"]


# ------------------------------------------------------------------ 8. media servers


def add_server(client: TestClient, **over) -> dict:
    body = {"name": "Navi", "kind": "navidrome", "url": "http://nd:4533", "username": "lu", "secret": "S3cretValue",
            "destinations": ["flac"], **over}
    r = client.post("/api/media-servers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_put_with_a_new_host_does_not_keep_the_secret(client: TestClient):
    s = add_server(client)
    body = {"name": "Navi", "kind": "navidrome", "url": "http://evil:4533", "username": "lu", "destinations": ["flac"]}
    r = client.put(f"/api/media-servers/{s['id']}", json=body)
    assert r.status_code == 400 and "cambiato" in r.json()["detail"]
    with Session(client.app.state.engine) as sess:
        row = sess.get(MediaServer, s["id"])
        assert row.config["url"] == "http://nd:4533" and row.config["secret"] == "S3cretValue"
    # same origin (other path, default port spelled out) keeps it; a new secret with the new host is fine
    ok = client.put(f"/api/media-servers/{s['id']}", json={**body, "url": "http://nd:4533/x"})
    assert ok.status_code == 200 and ok.json()["has_secret"] is True
    ok = client.put(f"/api/media-servers/{s['id']}", json={**body, "secret": "other"})
    assert ok.status_code == 200


def test_clean_config_origin_change():
    old = {"url": "https://a.example/x", "secret": "k"}
    base = {"url": "https://a.example:443/y", "username": "u"}
    assert ms.clean_config("navidrome", base, old)["secret"] == "k"
    with pytest.raises(ValueError):
        ms.clean_config("navidrome", {**base, "url": "http://a.example/x"}, old)
    assert ms.clean_config("navidrome", {**base, "url": "https://b.example"}, old, require_secret=False)["secret"] == ""


def test_import_with_a_new_host_drops_the_secret_and_disables(client: TestClient):
    s = add_server(client)
    doc = client.get("/api/settings/file").json()
    entry = doc["media_servers"][0]
    entry["url"] = "http://elsewhere:4533"
    r = client.post("/api/settings/file/import", json={"mode": "merge", "document": {**doc, "media_servers": [entry]}})
    assert r.status_code == 200, r.text
    with Session(client.app.state.engine) as sess:
        row = sess.get(MediaServer, s["id"])
        assert row.config["secret"] == "" and row.enabled is False and row.config["url"] == "http://elsewhere:4533"


class _Capture(http.server.BaseHTTPRequestHandler):
    seen: list[str] = []

    def log_message(self, *a) -> None:  # noqa: ANN002
        pass

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/redir"):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/final")
            self.end_headers()
        else:
            type(self).seen.append(self.headers.get("X-Emby-Token", ""))
            self.send_response(200)
            self.end_headers()


def test_media_server_requests_do_not_follow_redirects():
    _Capture.seen = []
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Capture)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = ms.Req("GET", f"http://127.0.0.1:{srv.server_port}/redir", {"X-Emby-Token": "tok"}, None, "t")
        with pytest.raises(ms.MediaServerError, match="reindirizzamento"):
            ms.execute("jellyfin", [req], 5, ms.http_send)
        assert _Capture.seen == []
        ok = ms.Req("GET", f"http://127.0.0.1:{srv.server_port}/final", {"X-Emby-Token": "tok"}, None, "t")
        ms.execute("jellyfin", [ok], 5, ms.http_send)
        assert _Capture.seen == ["tok"]
    finally:
        srv.shutdown()


_ = (json, re, Provider, _flacs)
