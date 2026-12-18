"""Stateless review (DESIGN 14). Workspace as a session, destination check, verifica
cartella, history as information, retention, purchases without memory."""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from conftest import hash_tree, jpeg_bytes, txt, wait_loaded, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from sqlmodel import Session, select
from test_cleanup import album_id, do_cleanup, open_ws
from test_export import plan, run_export, std_profile
from test_export_opus_aac_playlists import put_profile, unique_flac
from test_history import export_blue, hist_rows, set_date
from test_integrity import corrupt_audio

from flacflow.core import dest_check, folder_check, history
from flacflow.db.models import (
    ArchiveMove,
    Changeset,
    HistoryFile,
    HistoryRun,
    ReplayGainCache,
    Rule,
    Track,
    utcnow,
)
from flacflow.main import create_app

# ------------------------------------------------------------------ 14.1 the workspace is a session


def ws_view(client: TestClient) -> dict:
    return client.get("/api/workspace").json()


def test_close_with_unexported_changes_asks_for_confirmation(client, library):
    open_ws(client)
    assert ws_view(client)["unexported_changes"] == {"tracks": 0, "albums": 0}
    set_date(client, "Blue", "2020")
    assert ws_view(client)["unexported_changes"] == {"tracks": 1, "albums": 1}
    rows = {a["name"]: a for a in client.get("/api/albums").json()}
    assert rows["Blue"]["unexported_changes"] == 1 and rows["Night"]["unexported_changes"] == 0
    r = client.delete("/api/workspace")
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "unexported_changes" and d["tracks"] == 1 and d["albums"] == 1
    assert ws_view(client)["status"] == "loaded"  # nothing was discarded
    assert client.delete("/api/workspace", params={"discard": "true"}).status_code == 204
    assert ws_view(client)["status"] == "empty"
    # reloading the same folder starts from the originals
    open_ws(client)
    aid = album_id(client, "Blue")
    tags = client.get(f"/api/albums/{aid}/tracks").json()["tracks"][0]
    assert "DATE" not in {k.upper() for k in tags["tags"]}
    ws = ws_view(client)
    assert ws["can_undo"] is False and ws["unexported_changes"]["tracks"] == 0
    with Session(client.app.state.engine) as s:
        assert s.exec(select(Changeset)).all() == []


def test_changes_carried_by_an_export_are_not_unexported(client, library):
    open_ws(client)
    set_date(client, "Blue", "2020")
    _, run = export_blue(client, ("flac",))
    assert run["totals"]["error"] == 0
    assert ws_view(client)["unexported_changes"]["tracks"] == 0
    set_date(client, "Blue", "2021")  # edited after the export
    assert ws_view(client)["unexported_changes"] == {"tracks": 1, "albums": 1}
    client.post("/api/workspace/undo")  # back to what the export carries
    assert ws_view(client)["unexported_changes"]["tracks"] == 0
    assert client.delete("/api/workspace").status_code == 204


def test_failed_export_leaves_changes_unexported(client, library, monkeypatch):
    from flacflow.core.export import runner

    open_ws(client)
    set_date(client, "Blue", "2020")
    monkeypatch.setattr(runner, "verify_flac", lambda *a, **k: (False, "boom"))
    export_blue(client, ("flac",))
    assert ws_view(client)["unexported_changes"]["tracks"] == 1  # verify_failed does not count


def test_session_state_goes_away_with_the_workspace(client, library):
    open_ws(client)
    engine = client.app.state.engine
    with Session(engine) as s:
        s.add(ReplayGainCache(key="k", kind="track", data={"x": 1}))
        s.commit()
    compare = client.app.state.compare
    compare.ensure()
    assert compare.current() is not None
    set_date(client, "Blue", "2020")
    assert client.delete("/api/workspace", params={"discard": "true"}).status_code == 204
    with Session(engine) as s:
        assert s.exec(select(ReplayGainCache)).all() == [] and s.exec(select(Track)).all() == []
        assert s.exec(select(Changeset)).all() == []
    assert compare.current() is None


def test_cleanup_discards_the_session_caches(client, library):
    open_ws(client)
    run = None
    pl = plan(client, ("flac",), [album_id(client, "Night")])
    run = run_export(client, pl)
    with Session(client.app.state.engine) as s:
        s.add(ReplayGainCache(key="k", kind="track", data={"x": 1}))
        s.commit()
    client.app.state.compare.ensure()
    assert do_cleanup(client, run, "keep").status_code == 200
    with Session(client.app.state.engine) as s:
        assert s.exec(select(ReplayGainCache)).all() == []
    assert client.app.state.compare.current() is None
    assert ws_view(client)["status"] == "loaded" and not ws_view(client)["can_undo"]


def test_unexported_changes_survive_a_restart(settings, library):
    with TestClient(create_app(settings)) as c:
        open_ws(c)
        set_date(c, "Blue", "2020")
    with TestClient(create_app(settings)) as c2:
        ws = ws_view(c2)
        assert ws["status"] == "loaded" and ws["unexported_changes"]["tracks"] == 1
        assert ws["can_undo"] is True
        assert c2.delete("/api/workspace").status_code == 409


# ------------------------------------------------------------------ 14.2 export without history


def test_plan_and_cleanup_are_identical_with_and_without_history(client, library, settings, monkeypatch):
    # Disk usage varies independently of history, even between two consecutive requests.
    monkeypatch.setattr("flacflow.core.export.space._free", lambda base: 10**10)
    open_ws(client)
    pl0, run = export_blue(client, ("flac", "mp3"))
    assert hist_rows(client)
    # the destination check re-runs after an export: wait until it sees the exported album, so
    # both plans carry the same check result
    blue = str(album_id(client, "Blue"))
    end = time.time() + 30
    while time.time() < end:
        st = client.get("/api/destination-check").json()
        if not st["running"] and blue in (st.get("albums") or {}):
            break
        time.sleep(0.05)
    else:
        raise TimeoutError(st)
    pl1 = plan(client, ("flac", "mp3"), [album_id(client, "Blue")])
    pv1 = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    albums1 = client.get("/api/albums").json()
    assert client.delete("/api/export-history").status_code == 200
    assert hist_rows(client) == []
    pl2 = plan(client, ("flac", "mp3"), [album_id(client, "Blue")])
    pv2 = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pl1 == pl2 and pl1["token"] == pl2["token"] and pl1["existing_count"] > 0
    assert pv1 == pv2
    assert client.get("/api/albums").json() == albums1
    for key in ("previous_exports", "duplicates"):
        assert key not in pl1
    assert all("exported" not in a and "duplicate" not in a and "modified_since_export" not in a for a in albums1)
    assert "previous" not in client.get(f"/api/export/runs/{run['id']}").json()


def test_run_request_ignores_the_removed_delete_previous(client, library, settings):
    open_ws(client)
    pl, _ = export_blue(client, ("flac",))
    prof = put_profile(client, flac={"template": "Moved/{album}/{track:02}"})
    pl2 = plan(client, ("flac",), [album_id(client, "Blue")], profile=prof)
    run = run_export(client, pl2, delete_previous={"flac": True})  # unknown field: ignored
    assert run["status"] == "done"
    assert any(settings.export_flac.rglob("01. E=mc2.flac"))  # the old file stays where it is
    assert (settings.export_flac / "Moved" / "Blue" / "01.flac").is_file()


def test_browse_has_no_exported_badge(client, library):
    open_ws(client)
    export_blue(client, ("flac",))
    ents = client.get("/api/browse", params={"path": "Acquisti"}).json()["entries"]
    assert ents and all("exported" not in e for e in ents)


def test_nothing_but_history_modules_reads_history_rows():
    """Static guard (DESIGN 14.5): history rows are written by the export runner and listed by the
    history routes; no other module queries them to decide something."""
    pkg = Path(history.__file__).parent.parent
    pat = re.compile(r"\b(HistoryFile|HistoryRun)\b")
    allowed = {"history.py", "models.py", "history_routes.py"}
    for p in pkg.rglob("*.py"):
        if "migrations" in p.parts or p.name in allowed:
            continue
        assert not pat.search(p.read_text()), p
    # cleanup writes ArchiveMove rows (information) and never reads them back
    text = (pkg / "core" / "cleanup.py").read_text()
    assert "select(ArchiveMove" not in text


# ------------------------------------------------------------------ 14.3 destination check


def wait_check(client: TestClient, timeout: float = 30) -> dict:
    time.sleep(0.05)  # let the job register as running

    def done():
        st = client.get("/api/destination-check").json()
        return st if not st["running"] and st["signature"] else None

    return wait_until(done, timeout, what="the destination check")


def album_row(client: TestClient, name: str) -> dict:
    return next(a for a in client.get("/api/albums").json() if a["name"] == name)


@pytest.mark.timeout(10)
def test_destination_check_can_restart_before_previous_worker_finishes(client, library, monkeypatch):
    profile = std_profile(client)
    open_ws(client)
    wait_check(client)
    started = threading.Event()

    def wait_for_restart(_state, cancel):
        if not started.is_set():
            started.set()
            cancel.wait(8)

    monkeypatch.setattr(client.app.state.dest_check, "_check", wait_for_restart)
    body = {"profile_id": profile["id"], "destinations": ["flac"], "force": True}
    assert client.post("/api/destination-check", json=body).status_code == 202
    assert started.wait(2)
    assert client.post("/api/destination-check", json=body).status_code == 202
    assert wait_check(client)["error"] is None


def test_destination_check_runs_at_load_and_flags_a_present_album(client, library, settings):
    std_profile(client)  # (it saves the seeded profile without extras: do it before the load)
    open_ws(client)
    first = wait_check(client)
    assert first["destinations"] == ["flac", "mp3"] and first["error"] is None
    assert album_row(client, "Blue")["dest_check"] is None  # nothing there yet
    export_blue(client, ("flac", "mp3"))
    assert client.delete("/api/workspace").status_code == 204
    assert client.get("/api/destination-check").json()["albums"] == {}  # not kept beyond the workspace
    open_ws(client)
    wait_check(client)
    chk = album_row(client, "Blue")["dest_check"]
    assert chk and {p["destination"] for p in chk["present"]} == {"flac", "mp3"}
    flac = next(p for p in chk["present"] if p["destination"] == "flac")
    assert flac["label"] == "FLAC" and flac["total"] >= 1
    assert flac["folder"].startswith(str(settings.export_flac)) and any(f.endswith(".flac") for f in flac["files"])
    assert chk["duplicates"] == []
    assert album_row(client, "Night")["dest_check"] is None
    # shown again in the export preview, never blocking
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Blue")])
    assert pl["ok"] and pl["destination_check"]["state"] == "done"
    assert any("già presente in FLAC" in w for w in pl["warnings"])
    assert str(album_id(client, "Blue")) in pl["destination_check"]["albums"]


def _two_sources(settings, name_b="Album X (remaster)"):
    src = settings.source
    for folder, album in (("Shop1/Album X", "Album X"), ("Shop2/Album X again", name_b)):
        for i in range(1, 4):
            unique_flac(
                src / folder / f"{i:02d} t.flac", 300 + i * 50,
                [("ARTIST", "Dup"), ("ALBUM", album), ("TITLE", f"t{i}"), ("TRACKNUMBER", str(i))],
                cover=jpeg_bytes(),
            )


def test_probable_duplicate_is_found_by_audio_md5_under_the_artist_folder(client, settings):
    _two_sources(settings)
    open_ws(client, "Shop1")
    run_export(client, plan(client, ("flac",)))
    assert client.delete("/api/workspace").status_code == 204
    open_ws(client, "Shop2")
    wait_check(client)
    chk = album_row(client, "Album X (remaster)")["dest_check"]
    assert chk["present"] == []  # another album folder: the path is free
    (dup,) = chk["duplicates"]
    assert dup["destination"] == "flac" and dup["tracks"] == 3 and dup["truncated"] is False
    assert any(p.endswith("Dup/Album X") for p in dup["paths"])
    assert dup["search"] == str(settings.export_flac / "Dup")
    client.post("/api/destination-check", json={"profile_id": std_profile(client)["id"], "destinations": ["flac"]})
    wait_check(client)
    pl = plan(client, ("flac",))
    assert pl["ok"]  # a warning, not an error
    assert any("probabile doppione" in w for w in pl["warnings"])
    # the MP3 destination is never searched for audio duplicates
    run_export(client, plan(client, ("mp3",)))
    client.post("/api/destination-check", json={
        "profile_id": std_profile(client)["id"], "destinations": ["mp3"], "force": True})
    wait_check(client)
    assert album_row(client, "Album X (remaster)")["dest_check"]["duplicates"] == []


def test_different_audio_is_not_a_duplicate(client, settings):
    src = settings.source
    for folder, album, base in (("Shop1/A", "A", 300), ("Shop2/B", "B", 700)):
        for i in range(1, 3):
            unique_flac(src / folder / f"{i:02d} t.flac", base + i * 50,
                        [("ARTIST", "Dup"), ("ALBUM", album), ("TITLE", f"t{i}"), ("TRACKNUMBER", str(i))])
    open_ws(client, "Shop1")
    run_export(client, plan(client, ("flac",)))
    client.delete("/api/workspace")
    open_ws(client, "Shop2")
    wait_check(client)
    assert album_row(client, "B")["dest_check"] is None


def test_duplicate_search_is_bounded(client, settings, monkeypatch):
    _two_sources(settings)
    open_ws(client, "Shop1")
    run_export(client, plan(client, ("flac",)))
    client.delete("/api/workspace")
    monkeypatch.setattr(dest_check, "MAX_FLAC_SCAN", 2)  # 3 files in Dup/Album X: the third is not read
    open_ws(client, "Shop2")
    wait_check(client)
    row = album_row(client, "Album X (remaster)")["dest_check"]
    assert row is None or all(d["truncated"] for d in row["duplicates"])
    assert client.get("/api/destination-check").json()["max_flac_scan"] == 2


def test_check_reruns_when_the_profile_changes_and_is_idempotent(client, library, settings):
    std_profile(client)
    open_ws(client)
    first = wait_check(client)
    prof = std_profile(client)
    again = client.post("/api/destination-check", json={"profile_id": prof["id"], "destinations": ["flac", "mp3"]})
    assert again.status_code == 202 and again.json()["started"] is False  # same configuration
    prof2 = put_profile(client, flac={"template": "Z/{album}/{track:02}"})
    r = client.post("/api/destination-check", json={"profile_id": prof2["id"], "destinations": ["flac"]})
    assert r.json()["started"] is True
    second = wait_check(client)
    assert second["signature"] != first["signature"] and second["destinations"] == ["flac"]
    assert client.post("/api/destination-check", json={"profile_id": 999, "destinations": ["flac"]}).status_code == 404
    # a stale check for another configuration is not shown in a preview
    pl = plan(client, ("flac", "mp3"), None)
    assert pl["destination_check"]["state"] == "stale"


def test_destination_check_never_writes(client, library, settings):
    open_ws(client)
    export_blue(client, ("flac",))
    before = hash_tree(settings.export_flac), hash_tree(settings.source)
    client.post("/api/destination-check", json={"profile_id": std_profile(client)["id"],
                                                "destinations": ["flac"], "force": True})
    wait_check(client)
    assert (hash_tree(settings.export_flac), hash_tree(settings.source)) == before


def test_closing_the_workspace_stops_and_forgets_the_check(client, library):
    open_ws(client)
    wait_check(client)
    client.delete("/api/workspace")
    st = client.get("/api/destination-check").json()
    assert st["albums"] == {} and not st["running"] and st["signature"] == ""


# ------------------------------------------------------------------ 14.4 verifica cartella


def wait_folder(client: TestClient, timeout: float = 60) -> dict:
    time.sleep(0.05)  # let the job register as running

    def done():
        st = client.get("/api/folder-check").json()
        return st if not st["running"] else None

    return wait_until(done, timeout, what="the folder check")


def start_check(client: TestClient, path: Path | str):
    return client.post("/api/folder-check", json={"path": str(path)})


def set_required(client: TestClient, tags: list[str]) -> None:
    with Session(client.app.state.engine) as s:
        for r in s.exec(select(Rule).where(Rule.type == "check_required", Rule.pipeline == "common")).all():
            r.params = {"tags": tags}
            s.add(r)
        s.commit()


def exported_night(client, settings) -> Path:
    set_required(client, ["TITLE", "ARTIST", "ALBUM"])
    open_ws(client)
    prof = put_profile(client, flac={"manifest": True})
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Night")], profile=prof)
    assert pl["ok"], pl
    assert run_export(client, pl)["totals"]["error"] == 0
    return settings.export_flac


def report(client: TestClient) -> dict:
    r = client.get("/api/folder-check/report")
    assert r.status_code == 200, r.text
    return r.json()


def test_folder_inventory_is_interruptible(client, settings, monkeypatch):
    from threading import Event

    entered, release = Event(), Event()
    manager = client.app.state.folder_check
    original = manager._collect

    def slow(folder, cancel):
        entered.set()
        release.wait(5)
        return original(folder, cancel)

    monkeypatch.setattr(manager, "_collect", slow)
    assert start_check(client, settings.export_flac).status_code == 202
    assert entered.wait(1)
    assert manager.progress()["running"]
    assert client.post("/api/folder-check/cancel").json()["cancelling"]
    release.set()
    wait_folder(client)
    assert report(client)["cancelled"]


def test_folder_check_of_a_clean_export_is_all_ok(client, library, settings):
    root = exported_night(client, settings)
    assert start_check(client, root).status_code == 202
    wait_folder(client)
    rep = report(client)
    t = rep["totals"]
    assert t["files"] == 4 and t["ok"] == 4 and t["errors"] == 0 and t["warnings"] == 0
    assert t["manifest_problems"] == 0 and rep["manifests"][0]["manifest"]["ok"] >= 4
    assert rep["required_tags"] == ["TITLE", "ARTIST", "ALBUM"] and rep["required_tags_source"] == "common"
    assert {f["format"] for f in rep["files"]} == {"flac"}
    # the MP3 tree is decoded with ffmpeg
    assert start_check(client, settings.export_mp3).status_code == 202
    wait_folder(client)
    rep2 = report(client)
    assert rep2["totals"]["ok"] == 4 and {f["format"] for f in rep2["files"]} == {"mp3"}


def test_folder_check_reports_corrupt_missing_tags_cover_and_manifest(client, library, settings):
    root = exported_night(client, settings)
    files = sorted(root.rglob("*.flac"))
    corrupt_audio(files[0])  # decode error + sha256 differs from the manifest
    f1 = FLAC(files[1])
    del f1.tags["TITLE"]  # a required tag gone
    f1.clear_pictures()  # ... and the cover: the folder has no cover.jpg
    f1.save()
    victim = files[2]
    victim.write_bytes(victim.read_bytes() + b"\0" * 10)  # size differs from the manifest
    files[3].unlink()  # listed in the manifest, missing on disk
    assert start_check(client, root).status_code == 202
    wait_folder(client)
    rep = report(client)
    by = {f["path"]: f for f in rep["files"]}
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
    bad = by[rel(files[0])]
    assert bad["status"] == "error" and any(i["kind"] == "decode" for i in bad["issues"])
    miss = next(i for i in by[rel(files[1])]["issues"] if i["kind"] == "tags")
    assert txt(miss["message"]) == "Tag mancanti: TITLE" and miss["level"] == "warning"  # the rule only warns
    assert any(i["kind"] == "cover" for i in by[rel(files[1])]["issues"])
    assert rel(files[3]) not in by  # gone
    t = rep["totals"]
    assert t["errors"] >= 2 and t["files"] == 3
    man = rep["manifests"][0]["manifest"]
    reasons = {m["path"].split("/")[-1]: m["reason"] for m in man["mismatched"]}
    assert txt(reasons[files[0].name]) == "sha256 diverso"
    assert reasons[files[2].name].startswith("dimensione")
    assert [m.split("/")[-1] for m in man["missing"]] == [files[3].name]
    assert reasons[files[1].name] == "sha256 diverso"  # its tags and cover were edited too
    assert t["manifest_problems"] == 4
    # problems come first and the report downloads as JSON
    assert rep["files"][0]["status"] == "error"
    dl = client.get("/api/folder-check/report", params={"download": "true"})
    assert "attachment" in dl.headers["content-disposition"] and dl.json() == rep


def test_folder_check_reports_a_broken_mp3(client, library, settings):
    exported_night(client, settings)
    mp3 = sorted(settings.export_mp3.rglob("*.mp3"))[0]
    data = bytearray(mp3.read_bytes())
    for i in range(len(data) // 2, len(data) // 2 + 400):
        data[i] = 0xFF
    mp3.write_bytes(bytes(data))
    tags = ID3(mp3)
    tags.delall("TPE1")
    tags.save()
    assert start_check(client, settings.export_mp3).status_code == 202
    wait_folder(client)
    f = next(f for f in report(client)["files"] if f["path"].endswith(mp3.name))
    kinds = {i["kind"] for i in f["issues"]}
    assert f["status"] == "error" and "tags" in kinds


def test_required_tags_come_from_the_common_check_required_rule(client):
    engine = client.app.state.engine
    with Session(engine) as s:
        tags, src = folder_check.required_tags(s)  # the seeded rule of the Common pipeline
        assert src == "common" and "TITLE" in tags and "ARTIST" in tags and "ALBUM" in tags
        for r in s.exec(select(Rule).where(Rule.type == "check_required")).all():
            r.params = {"tags": ["title", "composer"]} if r.pipeline == "common" else r.params
            s.add(r)
        s.commit()
        assert folder_check.required_tags(s) == (["TITLE", "COMPOSER"], "common")
        for r in s.exec(select(Rule).where(Rule.type == "check_required", Rule.pipeline == "common")).all():
            r.enabled = False
            s.add(r)
        s.commit()
        assert folder_check.required_tags(s) == (["TITLE", "ARTIST", "ALBUM"], "default")


def test_folder_check_accepts_only_folders_inside_the_export_roots(client, library, settings, tmp_path):
    for bad in (settings.source, tmp_path, "/etc", "relative/x", str(settings.export_flac / ".." / "..")):
        assert start_check(client, bad).status_code == 400, bad
    settings.export_flac.mkdir(parents=True, exist_ok=True)
    assert start_check(client, settings.export_flac / "nope").status_code == 400
    assert client.get("/api/folder-check/report").status_code == 404
    assert start_check(client, settings.export_flac).status_code == 202
    wait_folder(client)
    assert report(client)["error"]


def test_folder_check_is_read_only_busy_and_cancellable(client, library, settings, monkeypatch):
    root = exported_night(client, settings)
    before = hash_tree(root)
    release = __import__("threading").Event()
    real = folder_check.decode_check

    def slow(*a, **k):  # noqa: ANN002, ANN003
        release.wait(5)
        return real(*a, **k)

    monkeypatch.setattr(folder_check, "decode_check", slow)
    assert start_check(client, root).status_code == 202
    assert client.get("/api/folder-check").json()["running"] is True
    assert start_check(client, root).status_code == 409
    client.post("/api/folder-check/cancel")
    release.set()
    wait_folder(client)
    assert report(client)["cancelled"] is True
    assert hash_tree(root) == before


def test_folder_check_is_refused_while_exporting_and_notifies(client, library, settings, monkeypatch):
    root = exported_night(client, settings)
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    assert start_check(client, root).status_code == 409
    monkeypatch.undo()
    seen = []
    client.app.state.folder_check.on_event = lambda ev, data: seen.append((ev, data))
    corrupt_audio(sorted(root.rglob("*.flac"))[0])
    assert start_check(client, root).status_code == 202
    wait_folder(client)
    wait_until(lambda: seen, 10, 0.02, "the audit_problems notification")  # raised just after the job is idle
    assert seen[0][0] == "audit_problems" and seen[0][1]["errors"] >= 1


def test_old_audit_endpoints_are_gone(client):
    for path in ("/api/export-history/audit",):
        assert client.get(path).status_code in (404, 405)
    assert client.post("/api/export-history/audit", json={"mode": "quick"}).status_code in (404, 405)


# ------------------------------------------------------------------ 14.5 history is information only


def age(client: TestClient, run_id: int, days: int) -> None:
    with Session(client.app.state.engine) as s:
        r = s.get(HistoryRun, run_id)
        r.started_at = utcnow() - timedelta(days=days)
        r.finished_at = utcnow() - timedelta(days=days)
        s.add(r)
        s.commit()


def test_retention_prunes_old_runs_with_files_and_moves(client, library):
    open_ws(client)
    export_blue(client, ("flac",))
    export_blue(client, ("flac",), conflict="overwrite")
    runs = client.get("/api/export-history").json()["runs"]
    assert len(runs) == 2
    old, new = runs[1]["id"], runs[0]["id"]
    with Session(client.app.state.engine) as s:
        s.add(ArchiveMove(history_run_id=old, src_rel="x", archived_path="/a/x"))
        s.add(ArchiveMove(history_run_id=None, src_rel="orphan", archived_path="/a/o", moved_at=utcnow() - timedelta(days=200)))
        s.commit()
    age(client, old, 100)
    engine = client.app.state.engine
    assert history.get_retention_days(Session(engine)) == 90
    assert history.prune_old(engine) == 1
    with Session(engine) as s:
        assert [r.id for r in s.exec(select(HistoryRun)).all()] == [new]
        assert {f.run_id for f in s.exec(select(HistoryFile)).all()} == {new}
        assert s.exec(select(ArchiveMove)).all() == []  # the run's move and the old orphan one
    assert history.prune_old(engine) == 0


def test_retention_zero_keeps_everything_and_setting_roundtrip(client, library):
    g = client.get("/api/settings/general").json()
    assert g["history_retention_days"] == 90 and g["default_history_retention_days"] == 90
    open_ws(client)
    export_blue(client, ("flac",))
    rid = client.get("/api/export-history").json()["runs"][0]["id"]
    age(client, rid, 4000)
    assert client.put("/api/settings/general", json={"history_retention_days": 0}).json()["history_retention_days"] == 0
    assert history.prune_old(client.app.state.engine) == 0
    assert client.get("/api/export-history").json()["runs"]
    assert client.put("/api/settings/general", json={"history_retention_days": -1}).status_code == 400
    assert client.put("/api/settings/general", json={"history_retention_days": "x"}).status_code == 422
    # a shorter retention prunes at once
    assert client.put("/api/settings/general", json={"history_retention_days": 30}).status_code == 200
    assert client.get("/api/export-history").json()["runs"] == []


def test_retention_in_settings_export_and_import(client):
    assert client.get("/api/settings/file").json()["general"]["history_retention_days"] == 90
    client.put("/api/settings/general", json={"history_retention_days": 7})
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["history_retention_days"] == 7
    client.put("/api/settings/general", json={"history_retention_days": 120})
    pv = client.post("/api/settings/file/preview", json={"document": doc}).json()
    assert pv["valid"] and {"key": "history_retention_days", "old": 120, "new": 7} in pv["sections"]["general"]["changes"]
    assert client.post("/api/settings/file/import", json={"document": doc}).status_code == 200
    assert client.get("/api/settings/general").json()["history_retention_days"] == 7
    doc["general"]["history_retention_days"] = -5
    assert client.post("/api/settings/file/preview", json={"document": doc}).json()["valid"] is False
    old = client.get("/api/settings/file").json()
    del old["general"]["history_retention_days"]  # documents of older versions still import
    assert client.post("/api/settings/file/import", json={"document": old}).status_code == 200


def test_pruner_runs_at_startup(settings, library):
    with TestClient(create_app(settings)) as c:
        open_ws(c)
        export_blue(c, ("flac",))
        rid = c.get("/api/export-history").json()["runs"][0]["id"]
        age(c, rid, 365)
    with TestClient(create_app(settings)) as c2:
        end = time.time() + 5
        while time.time() < end and c2.get("/api/export-history").json()["runs"]:
            time.sleep(0.05)
        assert c2.get("/api/export-history").json()["runs"] == []


def test_pruner_repeats_daily(client):
    pr = history.RetentionPruner(client.app.state.engine, interval=0.05)
    calls = []
    orig = history.prune_old
    history.prune_old = lambda *a, **k: calls.append(1) or orig(*a, **k)  # type: ignore[assignment]
    try:
        pr.start()
        end = time.monotonic() + 10  # wait for the passes instead of a fixed sleep (slow runners)
        while len(calls) < 3 and time.monotonic() < end:
            time.sleep(0.02)
        pr.stop()
    finally:
        history.prune_old = orig
    assert len(calls) >= 3


# ------------------------------------------------------------------ migration 0018


def test_migration_0018_drops_the_stateful_columns_and_keeps_data(tmp_path):
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0017")
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('audit_last', '{}')"))
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('purchases_baseline_done', 'true')"))
        conn.execute(sa.text("INSERT INTO appsetting (key, value) VALUES ('disc_regex', '\"x\"')"))
        conn.execute(sa.text(
            "INSERT INTO seenpurchase (path, kind, status, first_seen, size, mtime_ns, flac_count, albums)"
            " VALUES ('a', 'folder', 'new', '2020-01-01', 0, 0, 1, '[]')"))
        conn.execute(sa.text(
            "INSERT INTO historyrun (id, started_at, workspace_rel, profile_name, destinations)"
            " VALUES (1, '2020-01-01', 'w', 'p', '[]')"))
        conn.execute(sa.text(
            "INSERT INTO historyfile (run_id, kind, destination, dest_path, base_path, size, mtime_ns,"
            " sha256, src_rel, src_size, album_folder_rel, album_title, album_artist, status, audit_state)"
            " VALUES (1, 'track', 'flac', '/x/a.flac', '/x', 3, 4, 'abc', 's', 1, 'f', 't', 'a', 'verified', 'intact')"))
    run_migrations(engine)
    with engine.connect() as conn:
        tables = {r[0] for r in conn.execute(sa.text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "seenpurchase" not in tables
        hcols = {r[1] for r in conn.execute(sa.text("PRAGMA table_info(historyfile)"))}
        assert not {"audit_state", "audit_at", "audit_detail"} & hcols and "sha256" in hcols
        ecols = {r[1] for r in conn.execute(sa.text("PRAGMA table_info(exportrun)"))}
        assert "previous_report" not in ecols and "replaygain_report" in ecols
        assert "AUTOINCREMENT" in conn.execute(sa.text("select sql from sqlite_master where name='exportrun'")).scalar().upper()
        assert {r[0] for r in conn.execute(sa.text("SELECT key FROM appsetting"))} == {"disc_regex", "tag_schema"}
        assert conn.execute(sa.text("SELECT sha256 FROM historyfile")).scalar() == "abc"
        idx = {r[1] for r in conn.execute(sa.text("PRAGMA index_list(historyfile)"))}
        assert "ix_historyfile_audit_state" not in idx
    command_down = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        command_down.attributes["connection"] = conn
        command.downgrade(command_down, "0017")
    with engine.connect() as conn:
        assert "seenpurchase" in {r[0] for r in conn.execute(sa.text("SELECT name FROM sqlite_master"))}


# ------------------------------------------------------------------ workspace load keeps the md5


def test_loader_stores_the_audio_md5_used_by_the_destination_check(client, library):
    open_ws(client)
    with Session(client.app.state.engine) as s:
        assert all(t.audio_md5 for t in s.exec(select(Track)).all())
    _ = (json, pytest, wait_loaded)


def test_folder_duplicate_groups_ignore_tags_and_covers(client, settings):
    root = settings.export_flac
    original = unique_flac(root / "album" / "track.flac", 440, [("TITLE", "song")], jpeg_bytes())
    unique_flac(root / "different.flac", 880, [("TITLE", "song")])
    copy = root / "mislabelled.flac"
    copy.write_bytes(original.read_bytes())
    changed = FLAC(copy)
    changed["TITLE"] = ["other title"]
    changed.clear_pictures()
    changed.save()
    assert start_check(client, root).status_code == 202
    wait_folder(client)
    assert report(client)["duplicates"] is None
    assert client.post("/api/folder-check", json={"path": str(root), "duplicates": True}).status_code == 202
    wait_folder(client)
    rep = report(client)
    assert rep["duplicates"] == [sorted([copy.name, original.relative_to(root).as_posix()])]
    assert len({item["audio"]["pcm_sha256"] for item in rep["files"]}) == 2
    assert FLAC(copy)["TITLE"] == ["other title"]


def test_scheduled_folder_check(client, settings, monkeypatch, tmp_path):
    from datetime import UTC, datetime

    from flacflow.core.audit_schedule import AuditSchedule

    url = "/api/folder-check/schedule"
    state = client.app.state
    assert client.get(url).json() == {"days": 0}
    assert client.put(url, json={"days": 1, "path": str(tmp_path.parent)}).status_code == 400
    root = settings.export_flac
    unique_flac(root / "track.flac", 440, [("TITLE", "song")])
    plan = client.put(url, json={"days": 7, "path": str(root), "duplicates": True}).json()
    due = datetime.fromisoformat(plan["due"])
    with monkeypatch.context() as m:
        m.setattr(state.exporter, "is_running", lambda: True)
        state.audits.tick(due)
        assert client.get(url).json() == plan
    state.audits.tick(datetime.now(UTC))
    assert state.folder_check.report() is None
    state.audits.tick(due)
    wait_folder(client)
    assert report(client)["duplicates"] == []
    stored = AuditSchedule(state).view()
    assert stored["last"]["status"] == "done" and stored["last"]["files"] == 1
    assert datetime.fromisoformat(stored["due"]) == due + timedelta(days=7)
    assert client.put(url, json={"days": 0}).json() == {"days": 0}
    state.audits.tick(due + timedelta(days=10))
    assert client.get(url).json() == {"days": 0}


def test_folder_check_respects_lower_integrity_limit(client, settings, make_flac):
    settings.max_integrity_workers = 1
    for i in range(6):
        make_flac(settings.export_flac / f"{i}.flac")
    before = hash_tree(settings.export_flac)
    assert start_check(client, settings.export_flac).status_code == 202
    wait_folder(client)
    assert client.app.state.gate.peak == 1
    assert report(client)["totals"]["files"] == 6
    assert hash_tree(settings.export_flac) == before
