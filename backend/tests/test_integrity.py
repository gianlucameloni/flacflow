"""Integrity check (DESIGN 12.1) and post-export verification (12.4-A)."""

from __future__ import annotations

import os
import stat
import threading
import time
from pathlib import Path

import pytest
from conftest import cleanup_post, txt, wait_loaded, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from sqlmodel import Session, select
from test_export import plan, run_export, std_profile

from flacflow.core import integrity
from flacflow.core.export import runner, verify
from flacflow.core.export.mp3_encoder import ProcessRegistry
from flacflow.core.procgate import ProcessGate
from flacflow.db.models import ExportItem, Track
from flacflow.main import create_app

# ------------------------------------------------------------------ helpers


def corrupt_audio(path: Path) -> None:
    data = bytearray(path.read_bytes())
    mid = len(data) * 3 // 4
    for i in range(mid, mid + 64):
        data[i] ^= 0xFF
    path.write_bytes(bytes(data))


def zero_md5(path: Path) -> None:
    """Blank the STREAMINFO MD5 (bytes 26..42 of the file: marker 4 + block header 4 + 18)."""
    data = bytearray(path.read_bytes())
    assert data[:4] == b"fLaC"
    data[26:42] = bytes(16)
    path.write_bytes(bytes(data))


def open_ws(client: TestClient) -> None:
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    wait_loaded(client)


def wait_integrity(client: TestClient, timeout: float = 30) -> dict:
    def done():
        st = client.get("/api/integrity").json()
        s = st["summary"]
        return st if not st["running"] and s["pending"] == 0 and s["running"] == 0 else None

    return wait_until(done, timeout, what="the integrity check")


def track_by_name(client: TestClient, name: str) -> dict:
    tr = client.get("/api/tracks").json()["tracks"]
    return next(t for t in tr if t["filename"] == name)


@pytest.fixture
def flac_ok(make_flac, tmp_path):
    return make_flac(tmp_path / "ok.flac", [("TITLE", "x")])


# ------------------------------------------------------------------ flac -t classification


def test_check_good_file(flac_ok):
    assert integrity.run_flac_test(flac_ok) == integrity.CheckResult("ok", None)


def test_check_truncated_file(flac_ok):
    data = flac_ok.read_bytes()
    flac_ok.write_bytes(data[: len(data) // 2])
    res = integrity.run_flac_test(flac_ok)
    assert res.status == "corrupt" and res.message


def test_check_corrupted_audio_bytes(flac_ok):
    corrupt_audio(flac_ok)
    res = integrity.run_flac_test(flac_ok)
    assert res.status == "corrupt" and res.message


def test_check_md5_zero_is_unverifiable(flac_ok):
    zero_md5(flac_ok)
    assert FLAC(flac_ok).info.md5_signature == 0
    res = integrity.run_flac_test(flac_ok)
    assert res.status == "unverifiable"


def test_check_md5_zero_but_corrupt_is_corrupt(flac_ok):
    zero_md5(flac_ok)
    corrupt_audio(flac_ok)
    assert integrity.run_flac_test(flac_ok).status == "corrupt"


def test_check_flac_missing_is_error(flac_ok, monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    res = integrity.run_flac_test(flac_ok)
    assert res.status == "error" and res.message["code"] == "integrity.flac_missing"


def test_check_unreadable_file_is_error(tmp_path):
    res = integrity.run_flac_test(tmp_path / "missing.flac")
    assert res.status == "error"


# ------------------------------------------------------------------ job (API)


def test_job_runs_after_load_and_flags_problems(client, library):
    corrupt_audio(library / "Nested/Rina/Blue/01 a.flac")
    zero_md5(library / "Qobuz/Live/CD1/01 x.flac")
    open_ws(client)
    st = wait_integrity(client)
    assert st["summary"]["total"] == 11 and st["summary"]["corrupt"] == 1
    assert st["summary"]["unverifiable"] == 1 and st["summary"]["ok"] == 9
    assert track_by_name(client, "01 a.flac")["integrity"]["status"] == "corrupt"
    assert track_by_name(client, "01 a.flac")["integrity"]["message"]
    assert track_by_name(client, "01 x.flac")["integrity"]["status"] == "unverifiable"
    albums = {a["name"]: a["integrity"] for a in client.get("/api/albums").json()}
    assert albums["Blue"]["corrupt"] == 1 and albums["Night"]["ok"] == 4


def test_cache_reused_and_invalidated_by_mtime(client, library):
    open_ws(client)
    wait_integrity(client)
    mgr = client.app.state.integrity
    ids = [t["id"] for t in client.get("/api/tracks").json()["tracks"]]
    assert mgr.enqueue(ids) == 0  # everything cached
    target = library / "OTOTOY/Night/1_01_T11.flac"
    st = target.stat()
    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert mgr.enqueue(ids) == 1  # only the touched file is rechecked
    wait_until(lambda: not mgr.is_running(), 30, 0.02, "the integrity job to finish")
    # the loaded mtime no longer matches the checked one: the planner/UI see it as not verified
    t = track_by_name(client, "1_01_T11.flac")
    assert t["integrity"]["status"] == "pending"
    assert t["integrity"]["stale"]
    assert client.post("/api/integrity/check", json={"all": True}).json()["queued"] == 11  # force


def test_on_demand_check_selection(client, library):
    open_ws(client)
    wait_integrity(client)
    blue = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    r = client.post("/api/integrity/check", json={"album_ids": [blue]})
    assert r.status_code == 202 and r.json()["queued"] == 1
    assert client.post("/api/integrity/check", json={}).status_code == 400
    wait_integrity(client)


def _fake_flac(tmp_path: Path, monkeypatch) -> Path:
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    pidfile = tmp_path / "pids"
    script = bindir / "flac"
    script.write_text(f"#!/bin/sh\necho $$ >> {pidfile}\nexec sleep 30\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    return pidfile


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # a zombie that nobody reaped counts as dead
    import subprocess

    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(out.stdout.strip()) and not out.stdout.strip().startswith("Z")


def test_cancel_kills_processes(settings, library, tmp_path, monkeypatch):
    pidfile = _fake_flac(tmp_path, monkeypatch)
    settings.max_encoders = 8
    settings.max_integrity_workers = 2
    with TestClient(create_app(settings)) as c:
        finished = []
        c.app.state.bus.listen("integrity.finished", lambda _: finished.append(c.app.state.integrity.progress()))
        open_ws(c)
        end = time.time() + 10
        while time.time() < end and (not pidfile.exists() or len(pidfile.read_text().split()) < 2):
            time.sleep(0.05)
        pids = [int(p) for p in pidfile.read_text().split()]
        assert len(pids) == 2  # independent of the eight shared slots
        assert all(alive(p) for p in pids)
        assert c.post("/api/integrity/cancel").json()["cancelling"] is True
        end = time.time() + 10
        while time.time() < end and c.app.state.integrity.is_running():
            time.sleep(0.05)
        assert not c.app.state.integrity.is_running()
        wait_until(lambda: finished)
        assert not finished[-1]["running"] and not finished[-1]["cancelling"]
        assert not any(alive(p) for p in pids)
        st = c.get("/api/integrity").json()["summary"]
        assert st["running"] == 0 and st["pending"] == 11  # nothing was recorded for the killed ones
        assert len(pidfile.read_text().split()) == len(pids)  # and no new process was started


def test_close_workspace_stops_job(settings, library, tmp_path, monkeypatch):
    pidfile = _fake_flac(tmp_path, monkeypatch)
    with TestClient(create_app(settings)) as c:
        open_ws(c)
        wait_until(pidfile.exists, 30, what="the fake flac to start")
        assert c.delete("/api/workspace").status_code == 204
        # the job winds down on its own thread: under a loaded (parallel) run that can take a moment
        end = time.time() + 15
        while c.app.state.integrity.is_running() and time.time() < end:
            time.sleep(0.05)
        assert not c.app.state.integrity.is_running()
        assert c.get("/api/workspace").json()["status"] == "empty"


# ------------------------------------------------------------------ shared semaphore


def test_gate_limits_concurrency():
    gate = ProcessGate(2)
    barrier_hits: list[int] = []

    def work():
        with gate.slot() as got:
            assert got
            barrier_hits.append(gate.active)
            time.sleep(0.05)

    ts = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert gate.peak == 2 and max(barrier_hits) <= 2 and gate.active == 0


def test_gate_wait_is_cancellable():
    gate = ProcessGate(1)
    cancel = threading.Event()
    with gate.slot() as got:
        assert got
        threading.Timer(0.2, cancel.set).start()
        with gate.slot(cancel) as got2:
            assert got2 is False


def test_export_and_integrity_share_the_gate(client, library, monkeypatch):
    gate: ProcessGate = client.app.state.gate
    open_ws(client)
    mgr = client.app.state.integrity
    ids = [t["id"] for t in client.get("/api/tracks").json()["tracks"]]
    mgr.enqueue(ids, force=True)
    pl = plan(client)
    run = run_export(client, pl, wait=False)
    mgr.enqueue(ids, force=True)
    end = time.time() + 60
    while time.time() < end and (
        client.get(f"/api/export/runs/{run['id']}").json()["status"] == "running" or mgr.is_running()
    ):
        time.sleep(0.05)
    assert gate.peak <= client.app.state.settings.max_encoders
    assert gate.peak >= 1 and gate.active == 0


# ------------------------------------------------------------------ planner


def corrupt_library(client, library) -> dict:
    corrupt_audio(library / "Nested/Rina/Blue/01 a.flac")
    open_ws(client)
    wait_integrity(client)
    return track_by_name(client, "01 a.flac")


def test_planner_blocks_corrupt_and_force_unblocks(client, library):
    t = corrupt_library(client, library)
    pl = plan(client, ("flac",))
    assert pl["ok"] is False
    bad = [i for i in pl["items"] if i["track_id"] == t["id"]]
    assert bad and bad[0]["integrity"] == "corrupt" and "corrotto" in bad[0]["errors"][0]
    assert not any(i["errors"] for i in pl["items"] if i["track_id"] != t["id"])
    # the run is refused too
    r = client.post("/api/export/runs", json={"profile_id": pl["profile_id"], "destinations": ["flac"],
                                               "album_ids": pl["album_ids"], "token": pl["token"]})
    assert r.status_code == 400
    # forcing changes the token and unblocks
    p = std_profile(client)
    forced = client.post("/api/export/plan", json={"profile_id": p["id"], "destinations": ["flac"],
                                                    "force_tracks": [t["id"]]}).json()
    assert forced["ok"] and forced["token"] != pl["token"]
    fi = next(i for i in forced["items"] if i["track_id"] == t["id"])
    assert fi["forced"] is True and any("Forzato" in w for w in fi["warnings"])
    # forcing an ok track does nothing
    other = next(x for x in client.get("/api/tracks").json()["tracks"] if x["id"] != t["id"])
    same = client.post("/api/export/plan", json={"profile_id": p["id"], "destinations": ["flac"],
                                                  "force_tracks": [other["id"]]}).json()
    assert not same["ok"] and not any(i["forced"] for i in same["items"])


def test_forced_run_recorded_verified_and_in_report(client, library, settings):
    t = corrupt_library(client, library)
    p = std_profile(client)
    pl = client.post("/api/export/plan", json={"profile_id": p["id"], "destinations": ["flac"],
                                                "force_tracks": [t["id"]]}).json()
    run = run_export(client, pl, force_tracks=[t["id"]])
    assert run["status"] == "done" and run["totals"]["error"] == 0
    assert run["totals"]["verified"] == pl["item_count"] and run["totals"]["verify_failed"] == 0
    assert [f["track_id"] for f in run["forced"]] == [t["id"]]
    items = client.get(f"/api/export/runs/{run['id']}/items?forced=true").json()
    assert items["total"] == 1 and items["items"][0]["forced"] is True
    assert "Forzato" in items["items"][0]["message"]


def test_planner_notes_unverifiable_and_warns_pending(client, library):
    zero_md5(library / "Qobuz/Live/CD1/01 x.flac")
    open_ws(client)
    wait_integrity(client)
    pl = plan(client, ("flac",))
    # a missing MD5 is an info note now (the export computes it), no longer a plan warning
    assert pl["ok"] and not any("verificabil" in w for w in pl["warnings"])
    assert any("senza MD5" in n for n in pl["notes"])
    u = next(i for i in pl["items"] if i["integrity"] == "unverifiable")
    assert u["warnings"] and not u["errors"]
    # not yet checked
    client.post("/api/integrity/check", json={"all": True})
    with Session(client.app.state.engine) as s:
        for tr in s.exec(select(Track)).all():
            tr.integrity_status = "pending"
            s.add(tr)
        s.commit()
    client.app.state.integrity.cancel()
    pl2 = plan(client, ("flac",))
    assert pl2["ok"] and any("non ancora completato" in w for w in pl2["warnings"])


# ------------------------------------------------------------------ post-export verification


def test_verify_flac_and_mp3_success_and_unverifiable_source(client, library, settings):
    zero_md5(library / "Qobuz/Live/CD1/01 x.flac")  # PCM-hash comparison path
    open_ws(client)
    wait_integrity(client)
    pl = plan(client)
    assert pl["ok"]
    run = run_export(client, pl)
    assert run["totals"]["verified"] == pl["item_count"] and run["totals"]["written"] == 0
    rows = client.get(f"/api/export/runs/{run['id']}/items?limit=100").json()["items"]
    assert all(r["status"] == "verified" and r["verify_enabled"] for r in rows)
    assert (settings.export_mp3 / "Yuki/Night/Disc 1/01. T11.mp3").is_file()


def test_verify_disabled_allows_keep_and_archive_but_blocks_delete(client, library):
    open_ws(client)
    p = std_profile(client)
    off = client.post("/api/export-profiles", json={
        **p, "name": "NoVerify", "flac": {**p["flac"], "verify": False}, "mp3": {**p["mp3"], "verify": False},
    }).json()
    assert off["flac"]["verify"] is False and p["flac"]["verify"] is True
    album = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    pl = plan(client, ("flac",), [album], profile=off)
    run = run_export(client, pl)
    assert run["totals"]["written"] == pl["item_count"] and run["totals"]["verified"] == 0
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert not pv["album_ids"] and pv["blocked"][0]["album_id"] == album
    assert pv["keep_album_ids"] == pv["archive"]["album_ids"] == [album]


def test_verify_failure_flac_tags(client, library, monkeypatch):
    open_ws(client)
    orig = runner.write_flac

    def bad_writer(src, dest, tags, *a, **kw):
        orig(src, dest, tags, *a, **kw)
        if dest.name.startswith("01"):
            f = FLAC(dest)
            f["TITLE"] = ["tampered"]
            f.save()

    monkeypatch.setattr(runner, "write_flac", bad_writer)
    album = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    pl = plan(client, ("flac",), [album])
    run = run_export(client, pl)
    assert run["totals"]["verify_failed"] == 1 and run["totals"]["verified"] == pl["item_count"] - 1
    assert run["errors"][0]["status"] == "verify_failed" and "Tag" in run["errors"][0]["message"]
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["album_ids"] == [] and "verifica fallita" in pv["blocked"][0]["reason"]
    r = cleanup_post(client, f"/api/export/runs/{run['id']}/cleanup", json={"mode": "keep"})
    assert r.status_code == 400  # nothing eligible, not even "keep"
    assert client.get("/api/albums").json()  # workspace untouched


def test_verify_failure_flac_audio_and_corrupt_output(client, library, monkeypatch):
    open_ws(client)
    orig = runner.write_flac

    def bad_writer(src, dest, tags, *a, **kw):
        orig(src, dest, tags, *a, **kw)
        corrupt_audio(dest)

    monkeypatch.setattr(runner, "write_flac", bad_writer)
    album = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    run = run_export(client, plan(client, ("flac",), [album]))
    assert run["totals"]["verify_failed"] == 1
    assert "flac -t" in run["errors"][0]["message"]


def test_verify_failure_mp3_id3(client, library, monkeypatch):
    open_ws(client)
    orig = runner.write_mp3

    def bad_writer(src, dest, tags, *a, **kw):
        orig(src, dest, tags, *a, **kw)
        t = ID3(dest)
        t.delall("TIT2")
        t.save(dest)

    monkeypatch.setattr(runner, "write_mp3", bad_writer)
    album = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    run = run_export(client, plan(client, ("mp3",), [album]))
    assert run["totals"]["verify_failed"] == 1 and "TIT2" in run["errors"][0]["message"]


def test_verify_mp3_unit_checks(tmp_path, make_flac):
    from conftest import jpeg_bytes

    from flacflow.core.export.images import PreparedImage
    from flacflow.core.export.mp3_encoder import write_mp3
    from flacflow.db.models import EncoderProfile

    src = make_flac(tmp_path / "s.flac", [("TITLE", "Été"), ("ARTIST", "A"), ("DATE", "2020-05-01")])
    tags = {"TITLE": ["Été"], "ARTIST": ["A"], "DATE": ["2020-05-01"], "X": ["y"]}
    cover = PreparedImage(jpeg_bytes(), "image/jpeg", 64, 64)
    for ver, v1 in (("2.4", False), ("2.3", True)):
        prof = EncoderProfile(name="p", mode="cbr", bitrate=128, id3_version=ver, id3v1=v1)
        out = tmp_path / f"o{ver}.mp3"
        write_mp3(src, out, tags, cover, prof, 44100, 2)
        assert verify.verify_mp3(0.3, out, tags, cover, ver, v1) == (True, None)
        # wrong expectations are detected
        ok, msg = verify.verify_mp3(0.3, out, tags, cover, ver, not v1)
        assert not ok and "ID3v1" in txt(msg)
        ok, msg = verify.verify_mp3(0.3, out, tags, None, ver, v1)
        assert not ok
        ok, msg = verify.verify_mp3(0.3, out, {**tags, "TITLE": ["Other"]}, cover, ver, v1)
        assert not ok and "TIT2" in txt(msg)
        ok, msg = verify.verify_mp3(5.0, out, tags, cover, ver, v1)
        assert not ok and "Durata" in txt(msg)
    ok, msg = verify.verify_mp3(0.3, out, tags, cover, "2.4" if ver == "2.3" else "2.3", v1)
    assert not ok and "Versione ID3" in txt(msg)
    # truncated/garbage data fails the decode
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(out.read_bytes()[:200] + b"\x00" * 2000)
    assert verify.verify_mp3(0.3, bad, tags, cover, "2.3", v1)[0] is False


def test_verify_cancel_kills_decoder(flac_ok, tmp_path, monkeypatch):
    pidfile = _fake_flac(tmp_path, monkeypatch)
    cancel = threading.Event()
    reg = ProcessRegistry()
    out: list = []

    def go():
        try:
            verify.verify_flac(flac_ok, flac_ok, {}, [], verify.CoverOptions(), registry=reg, cancel=cancel)
        except verify.VerifyCancelled:
            out.append("cancelled")

    t = threading.Thread(target=go)
    t.start()
    wait_until(pidfile.exists, 30, 0.02, "the fake flac to start")
    cancel.set()
    reg.kill_all()
    t.join(10)
    assert out == ["cancelled"]


def test_migration_0007_sets_verify_on_existing_profiles(tmp_path):
    import sqlalchemy as sa
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0006")
        conn.execute(sa.text(
            "INSERT INTO exportprofile (name, position, flac, mp3) "
            "VALUES ('Old', 0, '{\"template\": \"{title}\"}', '{\"cover_jpg\": true}')"
        ))
        conn.execute(sa.text(
            "INSERT INTO exportrun (workspace_id, profile_name, destinations, policy, status, created_at) "
            "VALUES (1, 'Old', '[\"flac\"]', 'skip', 'done', '2026-01-01')"
        ))
        conn.execute(sa.text(
            "INSERT INTO exportitem (run_id, album_name, destination, src_rel, path, status, kind) "
            "VALUES (1, 'a', 'flac', 'x', 'y', 'written', 'track')"
        ))
    run_migrations(engine)
    with Session(engine) as s:
        from flacflow.db.models import ExportProfile

        p = s.exec(select(ExportProfile)).one()
        assert p.flac["verify"] is True and p.mp3["verify"] is True and p.mp3["cover_jpg"] is True
        it = s.exec(select(ExportItem)).one()
        assert it.verify_enabled is False and it.forced is False  # old "written" still counts


def test_cleanup_eligibility_rules(client, library):
    from flacflow.core.cleanup import counts_as_exported

    mk = lambda status, ve: ExportItem(run_id=1, destination="flac", status=status, verify_enabled=ve)  # noqa: E731
    assert counts_as_exported(mk("verified", True))
    assert counts_as_exported(mk("written", False))
    assert not counts_as_exported(mk("written", True))  # verification was due and never finished
    assert not counts_as_exported(mk("verify_failed", True))
    assert not counts_as_exported(mk("verify_failed", False))
    assert not counts_as_exported(mk("error", False))


def test_recheck_keeps_previous_verdict_until_done(client, library, tmp_path, monkeypatch):
    corrupt_audio(library / "Nested/Rina/Blue/01 a.flac")
    open_ws(client)
    wait_integrity(client)
    pidfile = _fake_flac(tmp_path, monkeypatch)  # the recheck now hangs
    assert client.post("/api/integrity/check", json={"all": True}).json()["queued"] == 11
    wait_until(pidfile.exists, 30, 0.02, "the fake flac to start")
    assert track_by_name(client, "01 a.flac")["integrity"]["status"] == "corrupt"
    assert plan(client, ("flac",))["ok"] is False  # still blocked while the recheck runs
    client.post("/api/integrity/cancel")
    end = time.time() + 10
    while time.time() < end and client.app.state.integrity.is_running():
        time.sleep(0.05)
    assert track_by_name(client, "01 a.flac")["integrity"]["status"] == "corrupt"


def test_cancel_between_spawn_and_register_still_stops_the_process(tmp_path, monkeypatch):
    """A cancel that ran after ``Popen`` but before the process was registered used to leave it running."""
    from flacflow.core.export.mp3_encoder import ProcessRegistry
    from flacflow.core.integrity import run_flac_test

    _fake_flac(tmp_path, monkeypatch)  # a ``flac`` that sleeps 30 s
    cancel = threading.Event()
    cancel.set()  # the cancel (and its kill_all) already happened: the registry was empty then
    t0 = time.monotonic()
    with pytest.raises(InterruptedError):
        run_flac_test(tmp_path / "x.flac", ProcessRegistry(), cancel)
    assert time.monotonic() - t0 < 10


def test_verify_cancel_between_spawn_and_register_still_stops_the_decoder(flac_ok, tmp_path, monkeypatch):
    """The cancel (set + kill_all) ran before the decoder was registered: it must not run on."""
    _fake_flac(tmp_path, monkeypatch)  # a ``flac`` that sleeps 30 s
    cancel = threading.Event()
    cancel.set()
    t0 = time.monotonic()
    with pytest.raises(verify.VerifyCancelled):
        verify.verify_flac(flac_ok, flac_ok, {}, [], verify.CoverOptions(), registry=ProcessRegistry(), cancel=cancel)
    assert time.monotonic() - t0 < 10


def test_integrity_batch_only_returns_affected_rows(client, library):
    open_ws(client)
    wait_integrity(client)
    album = client.get("/api/albums").json()[0]
    tracks = client.get(f"/api/albums/{album['id']}/tracks").json()["tracks"]
    assert album["track_ids"] == [t["id"] for t in tracks]
    assert set(album["tag_keys"]) == {k for track in tracks for k in track["tags"]}
    first = tracks[0]
    result = client.post("/api/workspace/checks?kind=integrity", json=[first["id"], -1]).json()
    assert result["albums"] == {str(album["id"]): {"integrity": album["integrity"]}}
    assert result["tracks"] == {str(first["id"]): {"integrity": first["integrity"]}}
    analysis = client.post("/api/workspace/checks?kind=analysis", json=[first["id"]]).json()
    assert analysis["albums"] == {str(album["id"]): {"analysis": album["analysis"]}}
    assert analysis["tracks"] == {str(first["id"]): {"analysis": first["analysis"]}}


def test_enqueue_does_not_duplicate_active_track(client, library, monkeypatch):
    open_ws(client)
    wait_integrity(client)
    mgr = client.app.state.integrity
    tid = track_by_name(client, "1_01_T11.flac")["id"]
    started, release = threading.Event(), threading.Event()
    check = mgr._check_one

    def pause(track_id, cancel):
        started.set()
        assert release.wait(10)
        check(track_id, cancel)

    monkeypatch.setattr(mgr, "_check_one", pause)
    try:
        assert mgr.enqueue([tid], force=True) == 1
        assert started.wait(10)
        assert mgr.enqueue([tid], force=True) == 0
    finally:
        release.set()
    wait_until(lambda: not mgr.is_running(), 10, 0.02, "integrity")
    assert client.get("/api/integrity").json()["done"] == 1
