"""Regression tests for the second code review (races, limits...)."""

from __future__ import annotations

import pytest
from conftest import wait_until
from test_cleanup import album_id, open_ws
from test_export import plan, run_export
from test_export_roots import client1, one_root, put_bases, root  # noqa: F401
from test_history import cover_profile

# ------------------------------------------------------------------ 1. md5 fallback


# ------------------------------------------------------------------ 2. split album covers


def test_split_album_cover_not_claimed_by_sibling(library, client, settings):
    c = client
    open_ws(c)
    aid = album_id(c, "Night")
    tracks = c.get(f"/api/albums/{aid}/tracks").json()["tracks"]
    move = [t["id"] for t in tracks[:2]]
    r = c.post("/api/tracks/move", json={"track_ids": move, "target_album_id": None})
    assert r.status_code == 200, r.text
    r = c.patch("/api/tracks/tags", json={"track_ids": move, "ops": [{"op": "set", "key": "ALBUM", "values": ["Night B"]}]})
    assert r.status_code == 200, r.text
    p = cover_profile(c)
    a, b = album_id(c, "Night"), album_id(c, "Night B")
    pl = plan(c, ("flac",), [a, b], profile=p)
    assert pl["ok"], pl
    run_export(c, pl)
    covers = sorted(settings.export_flac.rglob("cover.jpg"))
    assert covers
    pl = plan(c, ("flac",), [a], profile=p)
    run_export(c, pl, conflict="overwrite")
    assert all(x.exists() for x in covers), "other album's cover.jpg deleted"


# ------------------------------------------------------------------ 3. cross-destination targets


# ------------------------------------------------------------------ 5. ID3 v2.3 multi-valued frames


def test_id3v23_multivalued_comment_roundtrips_through_verification(tmp_path):
    import shutil
    import subprocess

    from flacflow.core.export.id3 import build_id3, write_id3
    from flacflow.core.export.verify import _verify_id3

    mp3 = tmp_path / "x.mp3"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.3", "-q:a", "9", str(mp3)],
                   check=True)
    assert shutil.which("ffmpeg")
    tags = {"TITLE": ["T"], "COMMENT": ["one", "two"], "ARTIST": ["A", "B"], "MOOD": ["x", "y"]}
    write_id3(mp3, build_id3(tags, None, "2.3"), "2.3", False)
    ok, msg = _verify_id3(mp3, tags, None, "2.3", False)
    assert ok, msg


# ------------------------------------------------------------------ 6. queue race (integrity, analysis)


class _HookLock:
    """A lock that runs ``hook`` once, right after the first release made by thread ``thread``."""

    def __init__(self, thread: str, hook) -> None:  # noqa: ANN001
        import threading

        self._l = threading.Lock()
        self.thread, self.hook = thread, hook
        self.done = False  # set once the hook has returned

    def __enter__(self):  # noqa: ANN204
        self._l.acquire()
        return self

    def __exit__(self, *a):  # noqa: ANN002, ANN204
        import threading

        self._l.release()
        if self.hook is not None and threading.current_thread().name == self.thread:
            hook, self.hook = self.hook, None
            hook()
            self.done = True


def _race(client, name: str, status_attr: str) -> None:
    import time

    from sqlmodel import Session, select
    from test_integrity import wait_integrity

    from flacflow.db.models import Track

    open_ws(client)
    wait_integrity(client)
    mgr = getattr(client.app.state, name)
    with Session(client.app.state.engine) as s:
        ids = [t.id for t in s.exec(select(Track).order_by(Track.id)).all()][:2]
    a, b = ids
    deadline = time.time() + 20
    while mgr.is_running() and time.time() < deadline:
        time.sleep(0.05)
    mgr._lock = _HookLock(name, lambda: mgr.enqueue([b], force=True))
    mgr.enqueue([a], force=True)
    deadline = time.time() + 20
    while time.time() < deadline:
        # the hook runs right after a release: until it has fired, an empty queue and a stopped
        # job are only the moment before the second enqueue (not a stranded entry)
        if mgr._lock.done and not mgr._queue and not mgr.is_running():
            break
        time.sleep(0.05)
    assert mgr._lock.done, "the hooked enqueue never ran"
    assert not mgr._queue, "an entry queued while the last worker left was stranded"
    assert not mgr.is_running()
    with Session(client.app.state.engine) as s:
        assert getattr(s.get(Track, b), status_attr) not in ("pending", "running")


def test_integrity_queue_race_leaves_nothing_stranded(library, client):
    _race(client, "integrity", "integrity_status")


def test_analysis_queue_race_leaves_nothing_stranded(library, client):
    _race(client, "analysis", "analysis_status")


# ------------------------------------------------------------------ 7. forget history during an export


def test_forget_history_refused_while_export_runs(client, library, monkeypatch):
    import time

    from test_export import wait_run

    from flacflow.core.export import runner

    open_ws(client)

    def slow(src, dest, tags, pictures, cover, *, register_tmp, unregister_tmp, check_cancel, **_kw):
        for _ in range(100):
            check_cancel()
            time.sleep(0.02)

    monkeypatch.setattr(runner, "write_flac", slow)
    run = run_export(client, plan(client, ("flac",)), wait=False)
    assert client.delete("/api/export-history").status_code == 409
    assert client.delete("/api/export-history/1").status_code == 409
    client.post(f"/api/export/runs/{run['id']}/cancel")
    wait_run(client, run["id"])
    # The terminal run status is committed before the worker finishes the history record.
    wait_until(lambda: not client.app.state.exporter.is_running(), what="export worker shutdown")
    assert client.delete("/api/export-history").status_code == 200


# ------------------------------------------------------------------ 8. LAME tag CRC / preset label


def _lame(tmp_path, wav_args: list[str], lame_args: list[str]):
    import subprocess

    from flacflow.core.compare.mp3info import parse_mp3

    wav = tmp_path / "in.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=2:c=pink:r=44100:a=0.3",
                    *wav_args, str(wav)], check=True)
    out = tmp_path / "o.mp3"
    subprocess.run(["lame", "--quiet", *lame_args, str(wav), str(out)], check=True)
    return parse_mp3(out)


def test_lame_tag_crc_mono_mpeg1(tmp_path):
    info = _lame(tmp_path, ["-ac", "1"], ["-V2", "-m", "m"])
    assert info.channels == 1 and info.lame and info.lame["tag_crc_ok"] is True


def test_lame_tag_crc_mpeg2_stereo(tmp_path):
    info = _lame(tmp_path, ["-ac", "2", "-ar", "22050"], ["-V2", "--resample", "22.05"])
    assert info.version != 1 and info.lame and info.lame["tag_crc_ok"] is True


def test_lame_cbr_preset_label(tmp_path):
    info = _lame(tmp_path, ["-ac", "2"], ["--cbr", "-b", "256"])
    assert info.lame and info.lame["preset"] == "CBR 256"
    info = _lame(tmp_path, ["-ac", "2"], ["--abr", "192"])
    assert info.lame and info.lame["preset"] == "ABR 192"


# ------------------------------------------------------------------ 9. spectrogram wait / registry


def test_spectrogram_waits_boundedly_for_a_process_slot(tmp_path, make_flac):
    import time

    import pytest

    from flacflow.core import spectrogram
    from flacflow.core.procgate import ProcessGate

    src = make_flac(tmp_path / "a.flac", [("TITLE", "x")])
    gate = ProcessGate(1)
    t0 = time.monotonic()
    with gate.slot() as got:
        assert got
        with pytest.raises(spectrogram.Busy):
            spectrogram.generate(src, tmp_path / "c", "k", 500, 250, gate, wait_timeout=0.3)
    assert time.monotonic() - t0 < 5


def test_spectrogram_endpoint_503_when_busy_and_own_registry(library, client, monkeypatch):
    from flacflow.api import analysis_routes
    from flacflow.core import spectrogram

    open_ws(client)
    tid = client.get("/api/tracks").json()["tracks"][0]["id"]
    monkeypatch.setattr(spectrogram, "WAIT_TIMEOUT_S", 0.3)
    gate = client.app.state.gate
    held = [gate._sem.acquire() for _ in range(gate.limit)]
    try:
        r = client.get(f"/api/tracks/{tid}/spectrogram?w=500&h=250")
    finally:
        for _ in held:
            gate._sem.release()
    assert r.status_code == 503 and "riprova" in r.json()["detail"].lower()
    assert analysis_routes._SPECTROGRAM_PROCS is not client.app.state.analysis.registry


# ------------------------------------------------------------------ 10. upload caps, CSRF header

from test_compare import lib, mp3_bytes, wsc  # noqa: E402,F401

UPLOAD = "/api/compare/session/references/upload"


@pytest.mark.parametrize("extra", [{}, {"X-FlacFlow-Lang": "en"}], ids=["plain", "with_lang_header"])
def test_state_changing_requests_need_the_flacflow_header(client, extra):
    # the language header never stands in for the CSRF one
    for method in ("post", "put", "patch", "delete"):
        r = getattr(client, method)("/api/workspace/open", headers={"X-FlacFlow": "", **extra})
        assert r.status_code == 403 and "X-FlacFlow" in r.json()["detail"], method
    # reads (and the SSE stream) do not need it; with the header the request goes through
    assert client.get("/api/workspace", headers={"X-FlacFlow": ""}).status_code == 200
    assert client.delete("/api/workspace").status_code == 204


def test_upload_session_total_cap_enforced_while_streaming(wsc, lib, tmp_path, monkeypatch):  # noqa: F811
    import flacflow.api.compare_routes as routes

    data = mp3_bytes(tmp_path, lib)
    monkeypatch.setattr(routes, "MAX_SESSION_UPLOAD_BYTES", int(len(data) * 1.5))
    r = wsc.post(UPLOAD, files=[("files", ("01 Alpha.mp3", data, "audio/mpeg")),
                                ("files", ("02 Beta.mp3", data, "audio/mpeg"))])
    body = r.json()
    assert r.status_code == 200 and body["added"] == 1
    assert "sessione" in body["errors"][0]["error"]
    assert not any(p.stat().st_size == 0 for p in (wsc.app.state.settings.config / "tmp" / "compare").rglob("*.mp3"))


def test_upload_max_refs(wsc, lib, tmp_path, monkeypatch):  # noqa: F811
    from flacflow.core.compare import session as cs

    data = mp3_bytes(tmp_path, lib)
    monkeypatch.setattr(cs, "MAX_REFS", 1)
    r = wsc.post(UPLOAD, files=[("files", ("01 Alpha.mp3", data, "audio/mpeg")),
                                ("files", ("02 Beta.mp3", data, "audio/mpeg"))])
    body = r.json()
    assert body["added"] == 1 and "Troppi riferimenti" in body["errors"][0]["error"]


def test_chunked_upload_without_content_length_is_refused(wsc):  # noqa: F811
    def gen():
        yield b"--x\r\n"
        yield b"--x--\r\n"

    r = wsc.post(UPLOAD, content=gen(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 411


# ------------------------------------------------------------------ 11. comparison decode disk use


def test_decode_estimate_and_insufficient_disk(tmp_path, monkeypatch):
    import pytest

    from flacflow.core.compare import audio

    assert audio.estimate_decode_bytes(10, 48000, 2) == 10 * 48000 * 2 * 4 * 3

    class Usage:
        free = 1024

    monkeypatch.setattr(audio.shutil, "disk_usage", lambda p: Usage)
    with pytest.raises(audio.AudioCompareError, match="Spazio su disco insufficiente"):
        audio.analyse_pcm(tmp_path / "a", tmp_path / "b", tmp_path / "c", tmp_path / "w", 44100, 2, seconds=60)


def test_flac_reference_with_other_md5_is_decoded_at_capped_rate(client, settings):
    import subprocess

    from mutagen.flac import FLAC
    from synth import music_like, normalize, write_flac
    from test_compare import run_compare

    d = settings.source / "Hi" / "Night"
    src = d / "01 Alpha.flac"
    write_flac(src, normalize(music_like(96000, 6, seed=1, cutoff=30000)), 96000, bits=24)
    f = FLAC(src)
    if f.tags is None:
        f.add_tags()
    for k, v in [("ARTIST", "Yuki"), ("ALBUM", "Night"), ("TITLE", "Alpha"), ("TRACKNUMBER", "1/1")]:
        f.tags[k] = v
    f.save()
    ref = settings.export_flac / "old" / "01 Alpha.flac"
    ref.parent.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-af", "volume=0.9",
                    "-sample_fmt", "s32", "-map_metadata", "0", str(ref)], check=True)
    open_ws_at(client, "Hi")
    rep = run_compare(client, [str(ref.parent)])
    au = rep["items"][0]["audio"]
    assert au["md5_equal"] is False and au["rate"] == 48000


def open_ws_at(client, path: str) -> None:
    from conftest import wait_loaded

    assert client.post("/api/workspace/open", json={"path": path}).status_code == 202
    wait_loaded(client)


# ------------------------------------------------------------------ 13. matching


def test_duration_only_match_is_a_suggestion_not_auto_included():
    from test_compare import K

    from flacflow.core.compare import matching

    lib_ = [(1, K(track=1, title="alpha", dur=8.0)), (3, K(track=3, title="gamma", dur=10.5))]
    m = matching.match_one(K(album="", track=None, title="", dur=11.0), lib_)
    assert m["track_id"] == 3 and m["confidence"] < matching.MIN_AUTO_CONFIDENCE


def test_stale_track_ids_exclude_only_that_item(wsc, lib, settings):  # noqa: F811
    from test_compare import lame_ref, mp3_dir, wait_done

    d = mp3_dir(settings)
    for src in sorted(lib.glob("*.flac"))[:2]:
        lame_ref(src, d / f"{src.stem}.mp3", ["-V0"])
    assert wsc.post("/api/compare/session/references", json={"paths": [str(d)]}).status_code == 200
    s = wsc.app.state.compare.session
    refs = list(s.refs.values())
    assert all(r.included for r in refs)
    refs[0].track_id = 99999  # the track left the workspace after the match was made
    assert wsc.post("/api/compare/session/run", json={}).status_code == 202
    st = wait_done(wsc)
    assert st["status"] == "done", st
    rep = wsc.get("/api/compare/session/report").json()
    errs = [i for i in rep["items"] if i.get("error")]
    assert len(errs) == 1 and errs[0]["error"] == "traccia non più nel workspace"
    assert len(rep["items"]) == 2 and not refs[0].included
