"""Regression tests for the independent review findings (data safety first)."""

from __future__ import annotations

import io
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import cleanup_post, hash_tree, jpeg_bytes
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from PIL import Image
from sqlmodel import Session, select
from test_cleanup import album_id, do_cleanup, open_ws
from test_export import pcm_md5, plan, run_export, std_profile

from flacflow.core import cleanup, overlay
from flacflow.core.export import planner
from flacflow.core.export.flac_writer import PictureSpec, tmp_path_for, write_flac
from flacflow.core.export.images import CoverOptions, prepare, prepare_cover_jpg
from flacflow.core.export.runner import purge_temp_files
from flacflow.db.models import Track
from flacflow.main import create_app
from flacflow.settings import Settings


def export(client: TestClient, names: list[str], dests=("flac",), conflict=None) -> dict:
    ids = [album_id(client, n) for n in names]
    pl = plan(client, dests, ids)
    assert pl["ok"], pl
    return run_export(client, pl, conflict=conflict)


def preview(client, run, **q) -> dict:
    return client.get(f"/api/export/runs/{run['id']}/cleanup", params=q).json()


# ------------------------------------------------------------------ 1. skipped != exported


def test_skipped_flac_with_same_audio_is_verified(client, library, settings):
    open_ws(client)
    export(client, ["Blue"])  # first run writes the files
    run = export(client, ["Blue"], conflict="skip")  # second run: everything skipped
    assert run["totals"]["skipped"] > 0 and run["totals"]["written"] == 0
    pv = preview(client, run)
    assert len(pv["album_ids"]) == 1 and pv["unverified"] == []  # same STREAMINFO md5 -> verified
    assert do_cleanup(client, run, "delete", pv["file_count"]).status_code == 200


def test_skipped_unverifiable_flac_never_deletable(client, library, settings):
    open_ws(client)
    export(client, ["Blue"])
    dest = next((settings.export_flac).rglob("*.flac"))
    dest.write_bytes(b"not the same audio at all")  # a different/unreadable file in the way
    run = export(client, ["Blue"], conflict="skip")
    pv = preview(client, run)
    assert pv["album_ids"] == [] and len(pv["unverified"]) == 1
    before = hash_tree(settings.source)
    assert do_cleanup(client, run, "delete", 4).status_code == 400
    assert hash_tree(settings.source) == before
    # Explicit opt-in can enable Archive only.
    pv2 = preview(client, run, include_unverified="true")
    assert not pv2["album_ids"] and pv2["archive"]["album_ids"]
    dest.unlink()
    assert preview(client, run, include_unverified="true")["album_ids"] == []
    url = f"/api/export/runs/{run['id']}/cleanup"
    assert client.post(url, json={
        "mode": "delete", "include_unverified": True, "confirm_count": pv2["file_count"], "delete_token": pv2["delete_token"],
    }).status_code == 400
    assert hash_tree(settings.source) == before
    dest.write_bytes(b"not the same audio at all")
    r = cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup",
        json={"mode": "delete", "include_unverified": True, "confirm_count": pv2["file_count"], "delete_token": pv2["delete_token"]},
    )
    assert r.status_code == 400 and hash_tree(settings.source) == before


def test_skipped_unverifiable_allows_keep(client, library, settings):
    open_ws(client)
    export(client, ["Blue"])
    next(settings.export_flac.rglob("*.flac")).write_bytes(b"x")
    run = export(client, ["Blue"], conflict="skip")
    before = hash_tree(settings.source)
    assert do_cleanup(client, run, "keep").status_code == 200
    assert hash_tree(settings.source) == before
    assert "Blue" not in [a["name"] for a in client.get("/api/albums").json()]


def test_skipped_mp3_is_never_verifiable(client, library, settings):
    open_ws(client)
    export(client, ["Blue"], dests=("mp3",))
    run = export(client, ["Blue"], dests=("mp3",), conflict="skip")
    pv = preview(client, run)
    assert pv["album_ids"] == [] and len(pv["unverified"]) == 1


# ------------------------------------------------------------------ 2. changed since the run


def test_overlay_edit_after_export_blocks_delete_not_keep(client, library, settings):
    open_ws(client)
    run = export(client, ["Night"])
    night = album_id(client, "Night")
    tid = client.get(f"/api/albums/{night}/tracks").json()["tracks"][0]["id"]
    r = client.patch(
        "/api/tracks/tags",
        json={"track_ids": [tid], "ops": [{"op": "set", "key": "TITLE", "values": ["changed"]}]},
    )
    assert r.status_code == 200
    pv = preview(client, run)
    assert pv["album_ids"] == []
    assert pv["blocked"][0]["kind"] == "modified" and "riesporta" in pv["blocked"][0]["reason"]
    before = hash_tree(settings.source)
    assert do_cleanup(client, run, "delete", pv["file_count"]).status_code == 400
    assert hash_tree(settings.source) == before
    assert pv["unexported_album_ids"] == [night] and pv["keep_album_ids"] == [night]
    assert do_cleanup(client, run, "keep").status_code == 400
    # undoing the edit makes the state identical again
    assert client.post("/api/workspace/undo").status_code == 200
    assert len(preview(client, run)["album_ids"]) == 1
    assert preview(client, run)["unexported_album_ids"] == []
    # keep can now discard the edit only after the user confirms this album
    client.patch(
        "/api/tracks/tags",
        json={"track_ids": [tid], "ops": [{"op": "set", "key": "TITLE", "values": ["again"]}]},
    )
    url = f"/api/export/runs/{run['id']}/cleanup"
    assert client.post(url, json={"mode": "keep", "discard_album_ids": [night + 99]}).status_code == 400
    assert cleanup_post(client, url, json={"mode": "keep", "discard_album_ids": [night]}).status_code == 200


def test_source_changed_after_export_blocks_delete(client, library, settings):
    open_ws(client)
    run = export(client, ["Night"])
    f = next((settings.source / "Acquisti/OTOTOY/Night").glob("*.flac"))
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    pv = preview(client, run)
    assert pv["album_ids"] == [] and pv["blocked"][0]["kind"] == "modified"
    assert do_cleanup(client, run, "delete", 0).status_code == 400


# ------------------------------------------------------------------ 3. concurrent mutations


def test_parallel_edits_keep_history_linear(client, library):
    open_ws(client)
    night = album_id(client, "Night")
    tracks = client.get(f"/api/albums/{night}/tracks").json()["tracks"]
    ids = [t["id"] for t in tracks]
    original = {t["id"]: dict(t["tags"]) for t in tracks}
    n = 40

    def edit(i: int) -> int:
        r = client.patch(
            "/api/tracks/tags",
            json={
                "track_ids": [ids[i % len(ids)]],
                "ops": [{"op": "set", "key": f"X{i}", "values": [str(i)]}],
            },
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=16) as pool:
        codes = list(pool.map(edit, range(n)))
    assert codes == [200] * n
    hist = client.get("/api/history").json()
    assert [h["seq"] for h in hist["items"]] == list(range(1, n + 1))
    assert hist["cursor"] == n
    for _ in range(n):
        assert client.post("/api/workspace/undo").status_code == 200
    assert client.post("/api/workspace/undo").status_code == 409
    now = {t["id"]: dict(t["tags"]) for t in client.get(f"/api/albums/{night}/tracks").json()["tracks"]}
    assert now == original


def test_mutation_lock_is_reentrant_and_exposed():
    assert overlay.MUTATION_LOCK.acquire(blocking=False)
    try:
        with overlay.mutation(), overlay.mutation():
            pass
    finally:
        overlay.MUTATION_LOCK.release()


# ------------------------------------------------------------------ 4. long file names


def test_tmp_name_is_short_and_fixed():
    long = Path("/x") / ("あ" * 80 + ".flac")
    t = tmp_path_for(long)
    assert len(t.name.encode()) < 60 and t.name.endswith(".flac") and t.name.startswith(".fftmp-")
    assert t.parent == long.parent and tmp_path_for(long) != t


def test_write_flac_with_250_byte_filename(tmp_path, base_flac):
    name = "あ" * 81 + ".flac"  # 243 + 5 = 248 bytes
    assert 245 <= len(name.encode()) <= 255
    dest = tmp_path / "out" / name
    write_flac(base_flac, dest, {"TITLE": ["t"]}, [], CoverOptions())
    assert dest.is_file() and FLAC(dest).tags["TITLE"] == ["t"]
    assert not [p for p in dest.parent.iterdir() if p != dest]  # temp renamed away


def test_write_mp3_with_250_byte_filename(tmp_path, base_flac):
    from flacflow.core.export.mp3_encoder import ProcessRegistry, write_mp3
    from flacflow.db.models import EncoderProfile

    enc = EncoderProfile(name="x", mode="cbr", bitrate=128)
    dest = tmp_path / "out" / ("あ" * 81 + ".mp3")
    write_mp3(base_flac, dest, {"TITLE": ["t"]}, None, enc, 44100, 2, registry=ProcessRegistry())
    assert dest.is_file()


# ------------------------------------------------------------------ 5. case-variant destinations


def test_dircache_canonical_uses_existing_spelling(tmp_path):
    (tmp_path / "Rina" / "Blue").mkdir(parents=True)
    (tmp_path / "Rina" / "Blue" / "01. Song.flac").write_bytes(b"x")
    c = planner._DirCache(tmp_path)
    assert c.canonical("rina/BLUE/01. song.FLAC") == ("Rina/Blue/01. Song.flac", True)
    # new file in an existing (differently cased) directory keeps the real directory casing
    assert c.canonical("RINA/blue/02. New.flac") == ("Rina/Blue/02. New.flac", False)
    # partly new tree
    assert c.canonical("rina/Other/x.flac") == ("Rina/Other/x.flac", False)
    assert c.canonical("Nope/x.flac") == ("Nope/x.flac", False)


def _case_variant_dest(settings, make_flac_src: Path) -> Path:
    d = settings.export_flac / "RINA" / "blue"
    d.mkdir(parents=True)
    f = d / "01. e=MC2.flac"
    f.write_bytes(make_flac_src.read_bytes())
    return f


def test_plan_carries_real_path_and_runner_skips_it(client, library, settings, base_flac):
    open_ws(client)
    existing = _case_variant_dest(settings, base_flac)
    mtime = existing.stat().st_mtime_ns
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    item = pl["items"][0]
    assert item["path"] == "RINA/blue/01. e=MC2.flac" and item["exists"] is True
    run = run_export(client, pl, conflict="skip")
    assert run["totals"]["skipped"] >= 1 and run["totals"]["error"] == 0
    assert existing.stat().st_mtime_ns == mtime
    assert sorted(os.listdir(settings.export_flac)) == ["RINA"]  # no case-twin tree
    assert sorted(os.listdir(settings.export_flac / "RINA")) == ["blue"]


def test_overwrite_writes_into_existing_casing(client, library, settings, base_flac):
    open_ws(client)
    existing = _case_variant_dest(settings, base_flac)
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    run = run_export(client, pl, conflict="overwrite")
    assert run["totals"]["error"] == 0
    assert FLAC(existing).tags["TITLE"] == ["E=mc2"]
    assert sorted(os.listdir(settings.export_flac)) == ["RINA"]


def test_new_files_go_into_existing_directory_casing(client, library, settings):
    open_ws(client)
    (settings.export_flac / "RINA" / "blue").mkdir(parents=True)  # no file yet
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    assert pl["items"][0]["path"].startswith("RINA/blue/") and not pl["items"][0]["exists"]
    run_export(client, pl)
    assert sorted(os.listdir(settings.export_flac)) == ["RINA"]


# ------------------------------------------------------------------ 6. ID3 on source FLACs


def _id3_wrap(flac_bytes: bytes) -> bytes:
    body = b"\x00" * 200  # empty ID3v2.3 tag (padding only)
    size = len(body)
    syncsafe = bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
    return b"ID3\x03\x00\x00" + syncsafe + body + flac_bytes + b"TAG" + b"\x00" * 125


def test_source_id3_tags_do_not_survive_export(tmp_path, base_flac):
    src = tmp_path / "src.flac"
    src.write_bytes(_id3_wrap(base_flac.read_bytes()))
    assert src.read_bytes()[:3] == b"ID3" and src.read_bytes()[-128:-125] == b"TAG"
    md5 = FLAC(src).info.md5_signature
    dest = tmp_path / "out.flac"
    write_flac(src, dest, {"TITLE": ["x"]}, [], CoverOptions())
    raw = dest.read_bytes()
    assert raw[:4] == b"fLaC" and raw[-128:-125] != b"TAG"
    assert FLAC(dest).info.md5_signature == md5 and FLAC(dest).tags["TITLE"] == ["x"]
    assert pcm_md5(dest) == pcm_md5(base_flac)


# ------------------------------------------------------------------ 7. cover.jpg is always a JPEG


def test_cover_jpg_converts_png_even_with_wrong_mime():
    buf = io.BytesIO()
    Image.new("RGBA", (50, 50), (1, 2, 3, 255)).save(buf, "PNG")
    out = prepare_cover_jpg(buf.getvalue(), "image/jpeg", CoverOptions())
    assert out[:2] == b"\xff\xd8"
    jpg = jpeg_bytes()
    assert prepare_cover_jpg(jpg, "image/png", CoverOptions()) == jpg  # real JPEG: untouched


def test_cover_jpg_from_png_folder_image_end_to_end(client, library, settings):
    open_ws(client)
    blue = settings.source / "Acquisti/Nested/Rina/Blue"
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (9, 9, 9)).save(buf, "PNG")
    (blue / "cover.jpg").write_bytes(buf.getvalue())  # PNG bytes with a .jpg name
    client.delete("/api/workspace")
    open_ws(client)
    std = std_profile(client)
    body = {**std, "name": "WithCover", "flac": {**std["flac"], "cover_jpg": True}}
    prof = client.post("/api/export-profiles", json=body).json()
    pl = plan(client, ("flac",), [album_id(client, "Blue")], profile=prof)
    run_export(client, pl)
    cover = next(settings.export_flac.rglob("cover.jpg"))
    assert cover.read_bytes()[:2] == b"\xff\xd8"


# ------------------------------------------------------------------ 8. sanitizing


def test_leading_dots_and_vanishing_values_in_paths():
    from flacflow.core import template as tpl

    ctx = tpl.TemplateContext(tags={"TITLE": [".hidden"], "ALBUM": ["..."], "TRACKNUMBER": ["1"]})
    disabled = tpl.SanitizeConfig(dots_only="")
    res = tpl.render_path("{title}/{album}/{track:02}", ctx, disabled)
    assert res.segments[0] == "_hidden"
    assert res.sanitized_empty == ["album"]
    out, errors, _w = planner.render_output("{album}/{title}", ctx, disabled, "flac")
    assert any(e["code"] == "plan.empty_after_sanitize" for e in errors)
    out, errors, _w = planner.render_output("..{title}/x", ctx, tpl.SanitizeConfig(), "flac")
    assert out.startswith("__") and not errors
    # plain-text mode (rules/tag_set) is not path mode: nothing is rewritten
    assert tpl.render_text("{title}", ctx).text == ".hidden"


# ------------------------------------------------------------------ 10. forget only handled tracks


def test_failed_delete_keeps_tracks_in_workspace(client, library, settings, monkeypatch):
    open_ws(client)
    export_ids = [album_id(client, n) for n in ("Night", "Blue")]
    pl = plan(client, ("flac",), export_ids)
    run = run_export(client, pl)
    real = Path.unlink

    def flaky(path, *a, **kw):
        if "Night" in path.parts:
            raise OSError("disk on fire")
        return real(path, *a, **kw)

    monkeypatch.setattr(Path, "unlink", flaky)
    n = client.get(f"/api/export/runs/{run['id']}/cleanup").json()["file_count"]
    r = do_cleanup(client, run, "delete", n)
    assert r.status_code == 200
    rep = r.json()
    assert any("Night" in e for e in rep["errors"]) and len(rep["deleted"]) == 1
    assert (settings.source / "Acquisti/OTOTOY/Night").is_dir()
    names = sorted(a["name"] for a in client.get("/api/albums").json())
    assert names == ["Live", "Night"]  # Night still in the workspace, Blue forgotten
    assert not (settings.source / "Acquisti/Nested").exists()


# ------------------------------------------------------------------ 11. cleanup UX data


def test_mp3_only_run_delete_cannot_be_forced(client, library, settings):
    open_ws(client)
    run = export(client, ["Blue"], dests=("mp3",))
    pv = preview(client, run)
    assert pv["has_flac"] is False and not pv["album_ids"]
    before = hash_tree(settings.source)
    r = do_cleanup(client, run, "delete", pv["file_count"])
    assert r.status_code == 400 and pv["blocked"][0]["files"]
    assert hash_tree(settings.source) == before
    r = cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup",
        json={"mode": "delete", "confirm_count": pv["file_count"], "delete_token": pv["delete_token"], "allow_delete_without_flac": True},
    )
    assert r.status_code == 400
    assert hash_tree(settings.source) == before


def test_whole_folder_extra_files_are_listed_by_name(client, library, settings):
    open_ws(client)
    run = export(client, ["Blue"])
    pv = preview(client, run)
    assert pv["extra_files"] == [
        "Acquisti/Nested/Rina/Blue/._cover.jpg",
        "Acquisti/Nested/Rina/Blue/cover.jpg",
        "Acquisti/Nested/Rina/Blue/notes.pdf",
    ]
    assert pv["extra_files_more"] == 0
    assert pv["file_count"] == 4


def test_extra_files_capped(client, library, settings):
    open_ws(client)
    blue = settings.source / "Acquisti/Nested/Rina/Blue"
    for i in range(cleanup.EXTRA_CAP + 7):
        (blue / f"x{i:04d}.txt").write_text("x")
    client.delete("/api/workspace")
    open_ws(client)
    run = export(client, ["Blue"])
    pv = preview(client, run)
    assert len(pv["extra_files"]) == cleanup.EXTRA_CAP and pv["extra_files_more"] == 7 + 3


# ------------------------------------------------------------------ 12. thumbnails


def test_thumbnail_concurrent_requests(tmp_path):
    from flacflow.core.pictures import thumbnail

    src = tmp_path / "a.jpg"
    src.write_bytes(jpeg_bytes(size=(300, 300)))
    thumbs = tmp_path / "thumbs"

    def make(_):
        p = thumbnail(src, thumbs, 128, key="k")
        with Image.open(p) as im:
            im.load()
            return im.size

    with ThreadPoolExecutor(max_workers=16) as pool:
        sizes = list(pool.map(make, range(48)))
    assert set(sizes) == {(128, 128)}
    assert [p.name for p in thumbs.iterdir()] == ["k_128.jpg"]  # no stray temp files


# ------------------------------------------------------------------ 13. workspace load / ids / start lock


def test_workspace_ids_never_reused(client, library):
    ids = []
    for _ in range(3):
        open_ws(client)
        with Session(client.app.state.engine) as s:
            from flacflow.db.models import Workspace

            ids.append(s.exec(select(Workspace)).one().id)
        client.delete("/api/workspace")
    assert ids == sorted(set(ids)) and len(ids) == 3


def test_stale_loader_cannot_persist(client, library):
    open_ws(client)
    mgr = client.app.state.manager
    client.delete("/api/workspace")
    from flacflow.core.workspace import _Cancelled

    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(_Cancelled):
        mgr._persist(1, Path("."), [], {}, [], cancelled)
    # a late loader of an old id also finds nothing to write into
    live = threading.Event()
    with pytest.raises(_Cancelled):
        mgr._persist(999, Path("."), [], {}, [], live)
    with Session(client.app.state.engine) as s:
        assert s.exec(select(Track)).all() == []


def test_each_load_has_its_own_cancel_token(client, library):
    mgr = client.app.state.manager
    open_ws(client)
    first = mgr._cancel
    client.delete("/api/workspace")
    assert first.is_set()
    open_ws(client)
    assert mgr._cancel is not first and not mgr._cancel.is_set()


def test_export_start_is_serialized(client, library, monkeypatch):
    from flacflow.core.export.runner import ExportBusy, ExportManager

    open_ws(client)
    exporter: ExportManager = client.app.state.exporter
    gate = threading.Event()
    monkeypatch.setattr(ExportManager, "_run", lambda self, run_id, jobs, cfg: gate.wait(10))
    results: list[str] = []
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    barrier = threading.Barrier(8)

    def go(_):
        from flacflow.db.models import ExportProfile, Workspace

        with Session(client.app.state.engine) as s:
            ws = s.exec(select(Workspace)).one()
            prof = s.get(ExportProfile, pl["profile_id"])
            p = planner.make_plan(s, ws, client.app.state.settings, prof, ["flac"], pl["album_ids"])
            barrier.wait()
            try:
                exporter.start(s, ws, p, prof, "skip", None)
                results.append("ok")
            except ExportBusy:
                results.append("busy")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(go, range(8)))
    gate.set()
    exporter._thread.join(5)  # type: ignore[union-attr]
    assert results.count("ok") == 1 and results.count("busy") == 7


def test_migration_0005_keeps_data_and_adds_autoincrement(tmp_path):
    from alembic import command
    from sqlalchemy import text

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "m.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0004")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")  # (already off: no txn yet on this conn)
        conn.execute(text(
            "INSERT INTO workspace (id, root_rel, name, status, warnings, created_at, track_count,"
            " album_count, undo_cursor) VALUES (7, 'a', 'a', 'loaded', '[]', '2020-01-01', 1, 1, 0)"))
        conn.execute(text("INSERT INTO album (id, workspace_id, folder_rel, position) VALUES (3, 7, 'a', 0)"))
        conn.execute(text(
            "INSERT INTO exportrun (id, workspace_id, profile_name, destinations, policy, status,"
            " created_at) VALUES (5, 7, 'p', '[]', 'skip', 'done', '2020-01-01')"))
        conn.execute(text(
            "INSERT INTO exportitem (id, run_id, album_name, kind, destination, src_rel, path, status)"
            " VALUES (1, 5, 'x', 'track', 'flac', '', '', 'written')"))
    run_migrations(engine)
    with engine.connect() as conn:
        assert conn.execute(text("select id from workspace")).scalars().all() == [7]
        assert conn.execute(text("select workspace_id from album")).scalars().all() == [7]
        assert conn.execute(text("select run_id from exportitem")).scalars().all() == [5]
        for t in ("workspace", "exportrun"):
            sql = conn.execute(text(f"select sql from sqlite_master where name='{t}'")).scalar()
            assert "AUTOINCREMENT" in sql.upper()
        cols = {r[1] for r in conn.execute(text("pragma table_info(exportitem)"))}
        assert {"track_digest", "src_size", "src_mtime_ns"} <= cols
        assert conn.execute(text("pragma foreign_key_check")).all() == []


# ------------------------------------------------------------------ 14. temp purge


def test_purge_removes_both_patterns_and_spares_active(tmp_path):
    d = tmp_path / "a" / "b"
    d.mkdir(parents=True)
    new = d / f".fftmp-{uuid.uuid4().hex}.flac"
    old = d / ".01 x.flac.flacflow-tmp-0123456789ab"
    keep = d / f".fftmp-{uuid.uuid4().hex}.mp3"
    real = d / "01 x.flac"
    for p in (new, old, keep, real):
        p.write_bytes(b"x")
    assert purge_temp_files([tmp_path], {keep}) == 2
    assert not new.exists() and not old.exists() and keep.exists() and real.exists()


def test_startup_purges_synchronously(settings):
    stale = settings.export_flac / "x" / f".fftmp-{uuid.uuid4().hex}.flac"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"x")
    app = create_app(settings)
    with TestClient(app):
        assert not stale.exists()  # gone before the first request is served


# ------------------------------------------------------------------ 15. invalid keys


def test_rules_skip_invalid_tag_names_with_error_warning():
    from flacflow.core.rules import tag_from_path, tag_set
    from flacflow.core.rules.base import AlbumContext, TrackState

    t = TrackState(1, "01 a.flac", "a/01 a.flac", "a", None, None, {"TITLE": ["a"]}, [])
    ctx = AlbumContext(1, "a", "a", None, [t])
    res = tag_set.run(ctx, tag_set.Params(tag="BAD=KEY", value="x", mode="overwrite"))
    assert res.tracks[0].tags == {"TITLE": ["a"]}
    assert res.warnings and res.warnings[0].severity == "error"
    p = tag_from_path.Params(pattern=r"^(?P<track>\d+) (?P<naïve>.+)$", mode="overwrite")
    res = tag_from_path.run(ctx, p)
    assert "NAÏVE" not in res.tracks[0].tags and res.tracks[0].tags["TRACKNUMBER"] == ["1"]
    assert any(w.severity == "error" for w in res.warnings)


def test_planner_blocks_invalid_tag_keys(client, library):
    open_ws(client)
    with Session(client.app.state.engine) as s:
        t = s.exec(select(Track)).first()
        t.current_tags = {**t.current_tags, "BAD=KEY": ["x"]}
        s.add(t)
        s.commit()
        tid = t.id
    pl = plan(client, ("flac",))
    bad = next(i for i in pl["items"] if i["track_id"] == tid)
    assert any("Nome tag non valido" in e for e in bad["errors"]) and not pl["ok"]


# ------------------------------------------------------------------ 16. pass-through pictures


def test_source_cover_mode_does_not_decode():
    junk = b"\x89PNG-not-really-an-image" * 10
    out = prepare(junk, "image/png", CoverOptions("source"))
    assert out.data is junk and out.mime == "image/png"
    spec = PictureSpec(junk, "image/png", 3, "")
    assert spec.data == junk


def test_flac_embeds_source_picture_bytes_untouched(tmp_path, base_flac):
    jpg = jpeg_bytes(size=(80, 60))
    dest = tmp_path / "o.flac"
    write_flac(base_flac, dest, {}, [PictureSpec(jpg, "image/jpeg", 3, "")], CoverOptions("source"))
    pic = FLAC(dest).pictures[0]
    assert pic.data == jpg and (pic.width, pic.height) == (80, 60)


# ------------------------------------------------------------------ 18. host check / upload cap


def test_trusted_host_middleware(settings):
    settings = settings.model_copy(update={"allowed_hosts": "flac.example.lan, 192.168.1.5"})
    with TestClient(create_app(settings), base_url="http://flac.example.lan") as c:
        assert c.get("/api/workspace").status_code in (200, 404)
    with TestClient(create_app(settings), base_url="http://evil.example") as c:
        assert c.get("/api/workspace").status_code == 400
    # the container healthcheck calls 127.0.0.1:8080 whatever FLACFLOW_ALLOWED_HOSTS says
    for base in ("http://127.0.0.1:8080", "http://localhost:8080"):
        with TestClient(create_app(settings), base_url=base) as c:
            assert c.get("/api/health").status_code == 200
    assert Settings().allowed_host_list == ["*"]


def test_upload_cap_rejects_before_spooling():
    import asyncio

    from flacflow.main import UploadCapMiddleware

    calls = []

    async def app(scope, receive, send):
        calls.append(scope["path"])

    sent: list[dict] = []

    async def send(msg):
        sent.append(msg)

    async def go(length: int):
        mw = UploadCapMiddleware(app)
        scope = {
            "type": "http", "method": "POST", "path": "/api/pictures/upload",
            "headers": [(b"content-length", str(length).encode())],
        }
        await mw(scope, None, send)

    asyncio.run(go(40 * 1024 * 1024))
    assert calls == [] and sent[0]["status"] == 413
    asyncio.run(go(1000))
    assert calls == ["/api/pictures/upload"]


def test_many_parallel_edits_do_not_exhaust_db_connections(client, library):
    """More concurrent edits than a bounded pool holds: requests waiting for MUTATION_LOCK must
    not starve the lock holder of a connection (QueuePool 5+10 timed out here)."""
    from sqlalchemy.pool import NullPool

    assert isinstance(client.app.state.engine.pool, NullPool)
    open_ws(client)
    night = album_id(client, "Night")
    ids = [t["id"] for t in client.get(f"/api/albums/{night}/tracks").json()["tracks"]]

    def edit(i: int) -> int:
        return client.patch(
            "/api/tracks/tags",
            json={"track_ids": [ids[i % len(ids)]], "ops": [{"op": "set", "key": f"Y{i}", "values": [str(i)]}]},
        ).status_code

    with ThreadPoolExecutor(max_workers=32) as pool:
        assert list(pool.map(edit, range(64))) == [200] * 64


@pytest.mark.parametrize("difference", ["tag", "picture", "overlay", "after_preview"])
def test_skipped_flac_must_match_export_metadata_before_delete(client, library, settings, difference):
    from mutagen.flac import Picture

    source = next(library.rglob("01 a.flac"))
    audio = FLAC(source)
    audio["X-SESSION"] = ["studio", "live"]
    pic = Picture()
    pic.type, pic.mime, pic.data = 4, "image/jpeg", jpeg_bytes()
    audio.add_picture(pic)
    audio.save()
    open_ws(client)
    export(client, ["Blue"])
    dest = next(settings.export_flac.rglob("*.flac"))
    if difference == "overlay":
        aid = album_id(client, "Blue")
        tid = client.get(f"/api/albums/{aid}/tracks").json()["tracks"][0]["id"]
        assert client.patch("/api/tracks/tags", json={
            "track_ids": [tid], "ops": [{"op": "set", "key": "COMMENT", "values": ["New"]}],
        }).is_success
    elif difference != "after_preview":
        copy = FLAC(dest)
        if difference == "tag":
            del copy["X-SESSION"]
        else:
            copy.clear_pictures()
        copy.save()
    before = hash_tree(settings.source)
    run = export(client, ["Blue"], conflict="skip")
    pv = preview(client, run)
    if difference == "after_preview":
        assert pv["album_ids"]
        copy = FLAC(dest)
        del copy["X-SESSION"]
        copy.save()
    else:
        assert not pv["album_ids"] and pv["unverified"]
    assert pcm_md5(source) == pcm_md5(dest)
    response = cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={
        "mode": "delete", "confirm_count": 4, "delete_token": pv["delete_token"],
    })
    assert response.status_code in (400, 409)
    assert hash_tree(settings.source) == before


def test_skipped_profile_can_omit_an_original_field(client, library, settings):
    src = next(library.rglob("01 a.flac"))
    audio = FLAC(src)
    audio["X-SESSION"] = ["Studio"]
    audio.save()
    open_ws(client)
    aid = album_id(client, "Blue")
    tid = client.get(f"/api/albums/{aid}/tracks").json()["tracks"][0]["id"]
    assert client.patch("/api/tracks/tags", json={
        "track_ids": [tid], "ops": [{"op": "remove", "key": "X-SESSION"}],
    }).is_success
    export(client, ["Blue"])
    pv = preview(client, export(client, ["Blue"], conflict="skip"))
    assert not pv["album_ids"] and pv["blocked"]
    assert pv["archive"]["album_ids"] == [aid]
    assert FLAC(src)["X-SESSION"] == ["Studio"]


def test_startup_keeps_unrelated_files_with_temporary_markers(settings, library):
    root = settings.export_flac
    root.mkdir(parents=True)
    for name in (".fftmp-notes.txt", ".session.flacflow-tmp-notes.txt",
                 ".fftmp-Backup.flac", ".x.flac.flacflow-tmp-abc123", ".fftmp-" + "0" * 32 + ".flac.bak"):
        (root / name).write_bytes(next(library.rglob("01 a.flac")).read_bytes())
    before = hash_tree(root)
    with TestClient(create_app(settings)):
        assert hash_tree(root) == before
