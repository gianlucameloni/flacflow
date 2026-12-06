"""Phase 7b: export history, 'already exported' marks, previous exports, simplified cleanup."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import sqlalchemy as sa
from conftest import hash_tree
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from sqlmodel import Session, select
from test_cleanup import album_id, do_cleanup, open_ws
from test_export import plan, run_export, std_profile
from test_integrity import corrupt_library

from flacflow.core import history, settings_io, spectrogram
from flacflow.core.export import runner
from flacflow.db.models import HistoryFile, HistoryRun


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def set_date(client: TestClient, name: str, date: str) -> None:
    aid = album_id(client, name)
    ids = [t["id"] for t in client.get(f"/api/albums/{aid}/tracks").json()["tracks"]]
    r = client.patch(
        "/api/tracks/tags", json={"track_ids": ids, "ops": [{"op": "set", "key": "DATE", "values": [date]}]}
    )
    assert r.status_code == 200, r.text


def export_blue(client: TestClient, dests=("flac", "mp3"), profile=None, **extra) -> tuple[dict, dict]:
    pl = plan(client, dests, [album_id(client, "Blue")], profile=profile)
    assert pl["ok"], pl
    return pl, run_export(client, pl, **extra)


def cover_profile(client: TestClient) -> dict:
    p = std_profile(client)
    return client.post("/api/export-profiles", json={
        **p, "name": "Cover", "flac": {**p["flac"], "cover_jpg": True}, "mp3": {**p["mp3"], "cover_jpg": True},
    }).json()


def hist_rows(client: TestClient) -> list[HistoryFile]:
    with Session(client.app.state.engine) as s:
        return list(s.exec(select(HistoryFile).order_by(HistoryFile.id)).all())


def prev(pl: dict, dest: str) -> list[dict]:
    return pl["previous_exports"][dest]


# ------------------------------------------------------------------ recording


def test_history_records_verified_files_with_sha256(client, library, settings):
    open_ws(client)
    pl, run = export_blue(client)
    assert run["totals"]["verified"] == pl["item_count"] + len(pl["covers"]) - run["totals"]["skipped"]
    rows = hist_rows(client)
    assert rows and all(r.status == "verified" for r in rows)
    flac = next(r for r in rows if r.destination == "flac" and r.kind == "track")
    f = settings.export_flac / flac.dest_path
    assert flac.sha256 == sha(f) and flac.size == f.stat().st_size and flac.mtime_ns == f.stat().st_mtime_ns
    assert flac.src_rel == "Acquisti/Nested/Rina/Blue/01 a.flac"
    assert flac.src_md5 and flac.src_md5 == f"{FLAC(f).info.md5_signature:032x}"
    assert flac.album_folder_rel == "Acquisti/Nested/Rina/Blue" and flac.album_title == "Blue"
    assert flac.album_artist == "Rina"
    mp3 = next(r for r in rows if r.destination == "mp3" and r.kind == "track")
    assert mp3.sha256 == sha(settings.export_mp3 / mp3.dest_path)
    covers = [r for r in rows if r.kind == "cover"]
    for c in covers:
        root = settings.export_flac if c.destination == "flac" else settings.export_mp3
        assert c.sha256 == sha(root / c.dest_path) and c.src_rel == ""


def test_history_survives_cleanup_and_workspace_close(client, library, settings):
    open_ws(client)
    _, run = export_blue(client, ("flac",))
    n = len(hist_rows(client))
    assert n
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert do_cleanup(client, run, "delete", pv["file_count"]).status_code == 200
    client.delete("/api/workspace")
    assert client.get("/api/workspace").json()["status"] == "empty"
    assert len(hist_rows(client)) == n
    runs = client.get("/api/export-history").json()["runs"]
    assert len(runs) == 1 and runs[0]["workspace_rel"] == "Acquisti" and runs[0]["counts"]["flac"]["files"] == n


def test_unverified_files_are_not_recorded(client, library, monkeypatch):
    open_ws(client)
    monkeypatch.setattr(runner, "verify_flac", lambda *a, **k: (False, "boom"))
    pl, run = export_blue(client, ("flac",))
    assert run["totals"]["verify_failed"] >= 1
    rows = hist_rows(client)
    assert all(r.kind == "cover" for r in rows)  # tracks failed verification: not recorded
    assert not [r for r in rows if r.kind == "track"]


def test_verify_disabled_records_written(client, library):
    open_ws(client)
    p = std_profile(client)
    off = client.post("/api/export-profiles", json={
        **p, "name": "NoVerify", "flac": {**p["flac"], "verify": False}, "mp3": {**p["mp3"], "verify": False},
    }).json()
    export_blue(client, ("flac",), profile=off)
    rows = [r for r in hist_rows(client) if r.kind == "track"]
    assert rows and all(r.status == "written" and len(r.sha256) == 64 for r in rows)


def test_skipped_files_are_not_recorded(client, library):
    open_ws(client)
    export_blue(client, ("flac",))
    n = len(hist_rows(client))
    export_blue(client, ("flac",), conflict="skip")
    assert len(hist_rows(client)) == n  # nothing written -> nothing recorded; no empty run either
    assert len(client.get("/api/export-history").json()["runs"]) == 1


def test_overwrite_supersedes_previous_row_of_same_path(client, library):
    open_ws(client)
    export_blue(client, ("flac",))
    export_blue(client, ("flac",), conflict="overwrite")
    rows = [r for r in hist_rows(client) if r.kind == "track"]
    assert len(rows) == 2 and rows[0].removed_at is not None and rows[1].removed_at is None


# ------------------------------------------------------------------ "already exported" marks


def test_browse_badges_and_album_list(client, library, settings):
    open_ws(client)
    before = client.get("/api/browse", params={"path": "Acquisti"}).json()
    assert all(e["exported"] is None for e in before["entries"])
    export_blue(client, ("flac",))
    b = client.get("/api/browse", params={"path": "Acquisti"}).json()
    ent = {e["name"]: e for e in b["entries"]}
    assert ent["Nested"]["exported"]["exported"] == 1 and ent["Nested"]["exported"]["total"] == 1
    assert ent["Nested"]["exported"]["last_at"]
    assert ent["Qobuz"]["exported"] is None and ent["OTOTOY"]["exported"] is None
    # deeper folder, and a partial one (multi-disc Live counts once)
    n = client.get("/api/browse", params={"path": "Acquisti/Nested"}).json()["entries"][0]
    assert n["name"] == "Rina" and n["exported"]["exported"] == 1
    # export Night too: OTOTOY is now complete, Qobuz still empty
    pl = plan(client, ("flac",), [album_id(client, "Night")])
    run_export(client, pl)
    ent = {e["name"]: e for e in client.get("/api/browse", params={"path": "Acquisti"}).json()["entries"]}
    assert ent["OTOTOY"]["exported"]["exported"] == 1 == ent["OTOTOY"]["exported"]["total"]
    albums = {a["name"]: a for a in client.get("/api/albums").json()}
    assert albums["Blue"]["exported"]["tracks"] == 1 and albums["Blue"]["exported"]["at"]
    assert albums["Night"]["exported"]["tracks"] == 4 and albums["Live"]["exported"] is None


def test_modified_since_export_only_after_the_export(client, library, settings):
    open_ws(client)
    aid = album_id(client, "Blue")
    set_date(client, "Blue", "2020")  # edited BEFORE the export
    export_blue(client, ("flac",))
    row = {a["id"]: a for a in client.get("/api/albums").json()}[aid]
    assert row["modified_tracks"] > 0 and row["modified_since_export"] == 0
    time.sleep(0.05)
    set_date(client, "Blue", "2021")  # edited AFTER the export
    row = {a["id"]: a for a in client.get("/api/albums").json()}[aid]
    assert row["modified_since_export"] == 1
    client.post("/api/workspace/undo")  # the change is undone: nothing newer than the export
    row = {a["id"]: a for a in client.get("/api/albums").json()}[aid]
    assert row["modified_since_export"] == 0
    other = {a["name"]: a for a in client.get("/api/albums").json()}["Night"]
    assert other["modified_since_export"] == 0


def test_partial_badge_counts_albums(tmp_path, make_flac):
    from datetime import UTC, datetime

    m = history.FolderMatcher({"A/x": datetime(2026, 12, 6, tzinfo=UTC), "A/y/CD1": datetime(2026, 12, 7, tzinfo=UTC)})
    b = history.folder_badge({"A/x", "A/y", "A/z"}, m)
    assert b["exported"] == 2 and b["total"] == 3 and b["last_at"].startswith("2026-12-07")
    assert history.folder_badge({"B/q"}, m) is None


# ------------------------------------------------------------------ previous exports


def test_previous_export_by_path_states_and_token(client, library, settings):
    open_ws(client)
    cov = cover_profile(client)
    pl0, _ = export_blue(client, profile=cov)
    old = {d: next(r for r in hist_rows(client) if r.destination == d and r.kind == "track") for d in ("flac", "mp3")}
    assert plan(client, ("flac", "mp3"), [album_id(client, "Blue")], profile=cov)["previous_exports"] == {"flac": [], "mp3": []}
    set_date(client, "Blue", "2020")
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Blue")], profile=cov)
    assert pl["ok"]
    for d in ("flac", "mp3"):
        tracks = [p for p in prev(pl, d) if p["kind"] == "track"]
        assert len(tracks) == 1
        p = tracks[0]
        assert p["old_path"] == old[d].dest_path and p["new_path"] != p["old_path"]
        assert p["state"] == "unchanged" and p["album_name"].endswith("Blue") and p["src_rel"]
    covers = [p for d in ("flac", "mp3") for p in prev(pl, d) if p["kind"] == "cover"]
    assert covers and all(c["old_path"].endswith("cover.jpg") and c["state"] == "unchanged" for c in covers)
    # state changes move the token
    mp3_old = settings.export_mp3 / old["mp3"].dest_path
    mp3_old.write_bytes(mp3_old.read_bytes() + b"x")
    pl2 = plan(client, ("flac", "mp3"), [album_id(client, "Blue")], profile=cov)
    assert [p["state"] for p in prev(pl2, "mp3") if p["kind"] == "track"] == ["modified"]
    assert pl2["token"] != pl["token"]
    mp3_old.unlink()
    pl3 = plan(client, ("flac", "mp3"), [album_id(client, "Blue")], profile=cov)
    assert [p["state"] for p in prev(pl3, "mp3") if p["kind"] == "track"] == ["missing"]
    assert pl3["token"] not in (pl["token"], pl2["token"])
    # same mtime, same size, different content is caught by the size/mtime shortcut only when equal;
    # a touched (mtime-only) copy with identical bytes is still unchanged (sha256 decides)
    flac_old = settings.export_flac / old["flac"].dest_path
    os.utime(flac_old, ns=(1, 1))
    pl4 = plan(client, ("flac",), [album_id(client, "Blue")])
    assert [p["state"] for p in prev(pl4, "flac") if p["kind"] == "track"] == ["unchanged"]


def test_previous_export_found_by_md5_after_folder_rename(client, library, settings):
    open_ws(client)
    export_blue(client, ("flac",))
    old_path = next(r for r in hist_rows(client) if r.kind == "track").dest_path
    client.delete("/api/workspace")
    (settings.source / "Acquisti/Nested/Rina").rename(settings.source / "Acquisti/Nested/Rina2")
    open_ws(client)
    set_date(client, "Blue", "2021")
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    tr = [p for p in prev(pl, "flac") if p["kind"] == "track"]
    assert len(tr) == 1 and tr[0]["old_path"] == old_path and tr[0]["src_rel"].endswith("Rina2/Blue/01 a.flac")
    assert tr[0]["state"] == "unchanged"


def test_default_keeps_everything_and_switch_deletes_only_mp3(client, library, settings):
    open_ws(client)
    export_blue(client)
    olds = {(r.destination, r.kind): r.dest_path for r in hist_rows(client)}
    set_date(client, "Blue", "2020")
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Blue")])
    run = run_export(client, pl)  # default: all switches off
    assert run["totals"]["error"] == 0
    for (d, _k), p in olds.items():
        root = settings.export_flac if d == "flac" else settings.export_mp3
        assert (root / p).is_file()
    assert run["previous"]["counts"]["deleted"] == 0 and run["previous"]["counts"]["kept"] >= 2
    assert all(i["reason"] == "Eliminazione non richiesta" for i in run["previous"]["items"] if i["outcome"] == "kept")
    # run again with the MP3 switch on (the old files are still there; same planned paths now exist)
    set_date(client, "Blue", "2022")
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Blue")])
    assert {p["state"] for d in ("flac", "mp3") for p in prev(pl, d)} == {"unchanged"}
    run = run_export(client, pl, delete_previous={"mp3": True})
    rep = run["previous"]
    assert rep["requested"] == {"flac": False, "mp3": True, "opus": False}
    assert rep["counts"]["failed"] == 0 and rep["counts"]["deleted"] >= 2  # 2 mp3 tracks of the 2 old paths (+cover)
    mp3_deleted = [i for i in rep["items"] if i["outcome"] == "deleted"]
    assert all(i["destination"] == "mp3" for i in mp3_deleted)
    assert not any((settings.export_mp3 / i["old_path"]).exists() for i in mp3_deleted)
    flacs = [i for i in rep["items"] if i["destination"] == "flac"]
    assert flacs and all(i["outcome"] == "kept" for i in flacs)
    assert all((settings.export_flac / i["old_path"]).exists() for i in flacs)
    # the new mp3 files exist and so does the root; emptied old folders are pruned
    assert settings.export_mp3.is_dir()
    for i in mp3_deleted:
        assert not (settings.export_mp3 / Path(i["old_path"]).parent).exists() or any(
            (settings.export_mp3 / Path(i["old_path"]).parent).iterdir()
        )
    # history rows of the deleted files are marked removed
    removed = [r for r in hist_rows(client) if r.removed_at and "Eliminato" in (r.removed_reason or "")]
    assert len(removed) == len(mp3_deleted)


def test_pruning_stops_at_destination_root(client, library, settings):
    open_ws(client)
    export_blue(client, ("mp3",))
    set_date(client, "Blue", "2020")
    pl = plan(client, ("mp3",), [album_id(client, "Blue")])
    run_export(client, pl, delete_previous={"mp3": True})
    assert settings.export_mp3.is_dir()
    assert not (settings.export_mp3 / "Rina/Blue").exists()  # the old, now empty folder is gone
    assert (settings.export_mp3 / "Rina/[2020] Blue").is_dir()  # the new one stays


def test_exclude_keeps_selected_files(client, library, settings):
    open_ws(client)
    export_blue(client, ("flac",))
    old = next(r for r in hist_rows(client) if r.kind == "track").dest_path
    set_date(client, "Blue", "2020")
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    run = run_export(client, pl, delete_previous={"flac": True, "exclude": [f"flac:{old}"]})
    kept = [i for i in run["previous"]["items"] if i["old_path"] == old]
    assert kept[0]["outcome"] == "kept" and kept[0]["reason"] == "Escluso dalla selezione"
    assert (settings.export_flac / old).is_file()
    covers = [i for i in run["previous"]["items"] if i["kind"] == "cover"]
    assert all(c["outcome"] == "deleted" for c in covers)


def test_modified_old_file_is_never_deleted_and_sha_rechecked(client, library, settings, monkeypatch):
    open_ws(client)
    export_blue(client, ("flac",))
    old = next(r for r in hist_rows(client) if r.kind == "track").dest_path
    set_date(client, "Blue", "2020")
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    assert [p["state"] for p in prev(pl, "flac") if p["kind"] == "track"] == ["unchanged"]
    # the file changes after the plan was made, while the run is writing (same size: the
    # planner's cheap check could not see it) -> the sha256 re-check right before deleting does
    f = settings.export_flac / old
    orig = runner.write_flac

    def tamper(*a, **kw):
        orig(*a, **kw)
        data = bytearray(f.read_bytes())
        data[-1] ^= 0xFF
        f.write_bytes(bytes(data))

    monkeypatch.setattr(runner, "write_flac", tamper)
    run = run_export(client, pl, delete_previous={"flac": True})
    item = next(i for i in run["previous"]["items"] if i["old_path"] == old)
    assert item["outcome"] == "kept" and "Modificato" in item["reason"]
    assert f.is_file()
    monkeypatch.undo()
    # a modified file is reported as such in a fresh plan
    set_date(client, "Blue", "2023")
    pl2 = plan(client, ("flac",), [album_id(client, "Blue")])
    assert any(p["old_path"] == old and p["state"] == "modified" for p in prev(pl2, "flac"))


def test_nothing_deleted_when_new_file_fails_verification(client, library, settings, monkeypatch):
    open_ws(client)
    export_blue(client, ("flac",))
    olds = [r.dest_path for r in hist_rows(client)]
    set_date(client, "Blue", "2020")
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    monkeypatch.setattr(runner, "verify_flac", lambda *a, **k: (False, "boom"))
    run = run_export(client, pl, delete_previous={"flac": True})
    assert run["totals"]["verify_failed"] >= 1
    assert all((settings.export_flac / p).is_file() for p in olds)
    tr = [i for i in run["previous"]["items"] if i["kind"] == "track"]
    assert tr[0]["outcome"] == "kept" and "verificato" in tr[0]["reason"]


def test_never_delete_a_path_that_is_a_target_of_the_run(client, library, settings):
    open_ws(client)
    night = album_id(client, "Night")
    pl0 = plan(client, ("flac",), [night])
    run_export(client, pl0)
    items = sorted(pl0["items"], key=lambda i: i["track_id"])
    a, b = items[0], items[1]
    # the history says track A once went to the path that track B is planned to get now
    with Session(client.app.state.engine) as s:
        row = next(r for r in s.exec(select(HistoryFile)).all() if r.src_rel == a["src_rel"])
        row.dest_path = str(settings.export_flac / b["path"])
        s.add(row)
        s.commit()
    pl = plan(client, ("flac",), [night])
    entry = [p for p in prev(pl, "flac") if p["src_rel"] == a["src_rel"]]
    assert len(entry) == 1 and entry[0]["old_path"] == str(settings.export_flac / b["path"])
    assert entry[0]["state"] == "target"
    run = run_export(client, pl, conflict="overwrite", delete_previous={"flac": True})
    item = next(i for i in run["previous"]["items"] if i["src_rel"] == a["src_rel"])
    assert item["outcome"] == "kept" and "questo export" in item["reason"]
    assert (settings.export_flac / b["path"]).is_file()


def test_missing_old_files_are_marked_removed_at_run_start(client, library, settings):
    open_ws(client)
    export_blue(client, ("flac",))
    olds = [r.dest_path for r in hist_rows(client)]
    for p in olds:
        (settings.export_flac / p).unlink()
    set_date(client, "Blue", "2020")
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    assert {p["state"] for p in prev(pl, "flac")} == {"missing"}
    run = run_export(client, pl, delete_previous={"flac": True})
    assert run["previous"]["counts"]["gone"] == len(olds)
    assert all(r.removed_at for r in hist_rows(client) if r.dest_path in olds)
    assert plan(client, ("flac",), [album_id(client, "Blue")])["previous_exports"]["flac"] == []


# ------------------------------------------------------------------ history API


def test_history_list_files_and_forget(client, library, settings):
    open_ws(client)
    export_blue(client)
    export_blue(client, ("flac",), conflict="overwrite")
    runs = client.get("/api/export-history").json()["runs"]
    assert len(runs) == 2
    first = runs[-1]
    assert first["profile_name"] == "Standard" and set(first["counts"]) == {"flac", "mp3"}
    assert first["counts"]["flac"]["removed"] >= 1  # superseded by the second run
    files = client.get(f"/api/export-history/{first['id']}/files").json()
    assert files["total"] == len(files["files"]) and files["files"][0]["sha256"]
    assert client.get("/api/export-history/999/files").status_code == 404
    tree = hash_tree(settings.export_flac), hash_tree(settings.export_mp3)
    assert client.delete(f"/api/export-history/{first['id']}").status_code == 200
    assert client.delete(f"/api/export-history/{first['id']}").status_code == 404
    assert len(client.get("/api/export-history").json()["runs"]) == 1
    assert client.delete("/api/export-history").status_code == 200
    assert client.get("/api/export-history").json()["runs"] == [] and hist_rows(client) == []
    assert (hash_tree(settings.export_flac), hash_tree(settings.export_mp3)) == tree  # files untouched
    b = client.get("/api/browse", params={"path": "Acquisti"}).json()
    assert all(e["exported"] is None for e in b["entries"])


# ------------------------------------------------------------------ cleanup


def test_cleanup_modes_keep_and_delete_only(client, library, settings):
    open_ws(client)
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    run = run_export(client, pl)
    assert do_cleanup(client, run, "move").status_code == 422
    assert client.get("/api/settings/general").json().get("processed_dir") is None
    assert do_cleanup(client, run, "keep").status_code == 200


def test_forced_album_is_keep_only(client, library, settings):
    t = corrupt_library(client, library)
    p = std_profile(client)
    pl = client.post("/api/export/plan", json={"profile_id": p["id"], "destinations": ["flac"],
                                                "force_tracks": [t["id"]]}).json()
    run = run_export(client, pl, force_tracks=[t["id"]])
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert [a["album_id"] for a in pv["forced_albums"]] == [a["album_id"] for a in pv["forced_albums"]] and pv["forced_albums"]
    forced_id = pv["forced_albums"][0]["album_id"]
    assert forced_id not in pv["album_ids"]
    assert all(forced_id != a for a in pv["album_ids"])
    before = (settings.source / "Acquisti/Nested/Rina/Blue/01 a.flac").read_bytes()
    r = do_cleanup(client, run, "delete", pv["file_count"])
    assert (settings.source / "Acquisti/Nested/Rina/Blue/01 a.flac").read_bytes() == before
    assert (settings.source / "Acquisti/Nested/Rina/Blue").is_dir()
    assert r.status_code in (200, 400)
    names = [a["name"] for a in client.get("/api/albums").json()]
    assert "Blue" in names  # not forgotten by a delete
    assert do_cleanup(client, run, "keep").status_code == 200
    assert client.get("/api/workspace").json()["status"] == "empty"  # Blue was the only one left


# ------------------------------------------------------------------ settings import


def test_settings_import_processed_dir_is_ignored_with_warning(client):
    doc = client.get("/api/settings/file").json()
    assert "processed_dir" not in doc["general"]
    doc["general"]["processed_dir"] = "Fatti"
    pv = client.post("/api/settings/file/preview", json={"document": doc, "mode": "replace"}).json()
    assert pv["valid"] and any("Processati" in w for w in pv["warnings"])
    assert all(c["key"] != "processed_dir" for c in pv["sections"].get("general", {}).get("changes", []))
    r = client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"})
    assert r.status_code == 200 and r.json()["warnings"]
    assert "processed_dir" not in client.get("/api/settings/general").json()
    doc2 = client.get("/api/settings/file").json()
    doc2["processed_dir"] = "x"  # top-level: ignored as well
    pv2 = client.post("/api/settings/file/preview", json={"document": doc2, "mode": "merge"}).json()
    assert pv2["valid"] and pv2["warnings"]
    clean = client.get("/api/settings/file").json()
    assert client.post("/api/settings/file/preview", json={"document": clean}).json()["warnings"] == []
    _ = settings_io


# ------------------------------------------------------------------ migration


def test_migration_0009_drops_processed_setting_and_keeps_data(tmp_path):
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0008")
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('processed_dir', '\"_p\"')"))
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('disc_regex', '\"x\"')"))
    run_migrations(engine)
    with engine.connect() as conn:
        keys = {r[0] for r in conn.execute(sa.text("SELECT key FROM appsetting"))}
        assert keys == {"disc_regex"}
        assert conn.execute(sa.text("SELECT count(*) FROM historyrun")).scalar() == 0
        cols = {r[1] for r in conn.execute(sa.text("PRAGMA table_info(exportrun)"))}
        assert "previous_report" in cols
    with Session(engine) as s:
        assert s.exec(select(HistoryRun)).all() == []


# ------------------------------------------------------------------ spectrogram cache cap


def test_spectrogram_cache_is_pruned_oldest_first(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    now = time.time()
    for i in range(5):
        f = cache / f"k{i}-1000x500.png"
        f.write_bytes(b"x" * 1000)
        os.utime(f, (now - 100 + i, now - 100 + i))
    # k0 was just used: it becomes the freshest
    os.utime(cache / "k0-1000x500.png", (now, now - 100))
    keep = cache / "k4-1000x500.png"
    removed = spectrogram.prune_cache(cache, max_bytes=3000, keep=keep)
    left = sorted(p.name for p in cache.iterdir())
    assert removed == 2 and left == ["k0-1000x500.png", "k3-1000x500.png", "k4-1000x500.png"]
    (cache / ".tmp-in-flight.png").write_bytes(b"y" * 10_000)
    assert spectrogram.prune_cache(cache, max_bytes=0, keep=keep) == 2  # temp files are never touched
    assert (cache / ".tmp-in-flight.png").exists() and keep.exists()
