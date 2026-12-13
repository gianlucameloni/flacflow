"""Spectral analysis, hi-res authenticity and spectrograms (DESIGN 12.2)."""

from __future__ import annotations

import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
import synth
from conftest import wait_loaded, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from PIL import Image
from sqlmodel import Session

from flacflow.core import analysis, spectrogram
from flacflow.db.models import Track
from flacflow.main import create_app
from flacflow.settings import Settings

SECONDS = 8


def run(path: Path) -> dict:
    i = FLAC(path).info
    return analysis.analyze_file(path, i.sample_rate, i.bits_per_sample, i.channels, i.length)


@pytest.fixture
def mk(tmp_path):
    def _mk(name, x, sr, bits=24, pad=None):
        return synth.write_flac(tmp_path / f"{name}.flac", x, sr, bits, pad)

    return _mk


# ------------------------------------------------------------------ verdicts on synthetic signals


def test_hires_white_noise(mk):
    r = run(mk("a", synth.normalize(synth.white(96000, SECONDS), -6), 96000))
    assert r["verdict"] == "hires_ok" and r["confidence"] == "high"
    assert r["cutoff_hz"] == 48000 and r["bits"]["effective"] == 24


def test_hires_pink_noise_and_music_like(mk):
    for x in (
        synth.shaped(synth.white(96000, SECONDS), 96000),
        synth.music_like(96000, SECONDS),
    ):
        r = run(mk("a", synth.normalize(x, -3), 96000))
        assert r["verdict"] == "hires_ok", r["explanation"]
        assert r["cutoff_hz"] >= 40000


def test_upsampled_from_44k(mk):
    x = synth.lowpass(synth.white(96000, SECONDS), 96000, 20000)
    r = run(mk("a", synth.normalize(x, -6), 96000))
    assert r["verdict"] == "upsampled" and r["confidence"] == "high"
    assert r["brick_wall"] and 19800 <= r["cutoff_hz"] <= 21600


def test_upsampled_with_real_resampler(tmp_path, mk):
    """44.1 kHz full-band noise resampled to 96 kHz by ffmpeg's own resampler."""
    src = mk("src", synth.normalize(synth.white(44100, SECONDS), -6), 44100, 16)
    dst = tmp_path / "up.flac"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-af", "aresample=96000",
         "-sample_fmt", "s32", "-bits_per_raw_sample", "24", str(dst)],
        check=True,
    )  # fmt: skip
    r = run(dst)
    assert FLAC(dst).info.sample_rate == 96000
    assert r["verdict"] == "upsampled", r["explanation"]


def test_upsampled_music_like(mk):
    r = run(mk("a", synth.normalize(synth.music_like(96000, SECONDS, cutoff=21800), -3), 96000))
    assert r["verdict"] == "upsampled"


def test_lossy_16k_brickwall(mk):
    x = synth.lowpass(synth.white(44100, SECONDS), 44100, 16000)
    r = run(mk("a", synth.normalize(x, -6), 44100, 16))
    assert r["verdict"] == "lossy_source" and r["confidence"] == "high"
    assert r["brick_wall"] and 15900 <= r["cutoff_hz"] <= 16300


def test_lossy_music_like(mk):
    r = run(mk("a", synth.normalize(synth.music_like(44100, SECONDS, cutoff=16000), -3), 44100, 16))
    assert r["verdict"] == "lossy_source"


def test_lossy_at_19k_is_low_confidence(mk):
    r = run(mk("a", synth.normalize(synth.music_like(44100, SECONDS, cutoff=19000), -3), 44100, 16))
    assert r["verdict"] == "lossy_source" and r["confidence"] == "low"


def test_cd_full_band(mk):
    r = run(mk("a", synth.normalize(synth.white(44100, SECONDS), -6), 44100, 16))
    assert r["verdict"] == "cd_ok" and r["confidence"] == "high" and r["cutoff_hz"] == 22050


def test_cd_music_with_20k_filter(mk):
    r = run(mk("a", synth.normalize(synth.music_like(44100, SECONDS, cutoff=20300), -3), 44100, 16))
    assert r["verdict"] == "cd_ok"


def test_gradual_rolloff_is_not_accused(mk):
    """Music-like material fading smoothly above 10 kHz must not be called lossy."""
    x = synth.music_like(44100, SECONDS)
    spec = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(len(x), 1 / 44100)
    gain = 10 ** (-np.clip((f - 10000) / 1000, 0, None) * 4.5 / 20)  # ~ 4.5 dB per kHz
    x = np.fft.irfft(spec * gain[:, None], n=len(x), axis=0)
    r = run(mk("a", synth.normalize(x, -3), 44100, 16))
    assert r["verdict"] in ("inconclusive", "cd_ok"), r["explanation"]
    assert not r["brick_wall"]


def test_fake_24bit(mk):
    x = synth.normalize(synth.white(44100, SECONDS), -6)
    r = run(mk("a", x, 44100, 24, pad=16))
    assert r["verdict"] == "fake_24bit" and r["confidence"] == "high"
    assert r["bits"]["padded_bits"] == 8 and r["bits"]["effective"] == 16
    assert r["bits"]["common_zero_bits"] >= 8


def test_fake_24bit_and_upsampled_both_reported(mk):
    x = synth.lowpass(synth.white(96000, SECONDS), 96000, 20000)
    r = run(mk("a", synth.normalize(x, -6), 96000, 24, pad=16))
    assert {"fake_24bit", "upsampled"} <= set(r["findings"])
    assert r["verdict"] == "upsampled"


def test_true_24bit_is_not_fake(mk):
    r = run(mk("a", synth.normalize(synth.music_like(96000, SECONDS), -3), 96000, 24))
    assert "fake_24bit" not in r["findings"] and r["bits"]["padded_bits"] == 0


def test_pure_low_sine_inconclusive(mk):
    t = np.arange(44100 * SECONDS) / 44100
    x = (0.5 * np.sin(2 * np.pi * 100 * t))[:, None].repeat(2, 1)
    r = run(mk("a", x, 44100, 16))
    assert r["verdict"] == "inconclusive" and r["findings"] == ["inconclusive"]


def test_near_silence_and_silence_inconclusive(mk):
    quiet = synth.white(44100, SECONDS) * 10 ** (-75 / 20) * 0.3
    assert run(mk("q", quiet, 44100, 24))["verdict"] == "inconclusive"
    assert run(mk("s", np.zeros((44100 * SECONDS, 2)), 44100, 24))["verdict"] == "inconclusive"


def test_short_file_adapts_windows():
    assert len(analysis.plan_windows(600)) == 5
    short = analysis.plan_windows(6)
    assert 1 <= len(short) <= 5 and all(s >= 0 and s + ln <= 6 for s, ln in short)
    assert len(analysis.plan_windows(0.3)) == 1


def test_album_summary():
    s = analysis.album_summary(
        [("done", {"verdict": "hires_ok", "findings": ["hires_ok"]}),
         ("done", {"verdict": "upsampled", "findings": ["upsampled", "fake_24bit"]}),
         ("pending", None), ("error", None)]
    )  # fmt: skip
    assert s["done"] == 2 and s["suspects"] == 1 and s["worst"] == "upsampled"
    assert s["pending"] == 1 and s["error"] == 1 and s["by_finding"]["fake_24bit"] == 1


def test_repo_sample_library_does_not_crash():
    root = Path(__file__).resolve().parents[2] / "dev" / "source"
    files = sorted(root.rglob("*.flac"))[:12] if root.is_dir() else []
    if not files:
        pytest.skip("no sample library")
    for p in files:
        assert run(p)["verdict"] in analysis.VERDICTS


# ------------------------------------------------------------------ spectrogram


def test_spectrogram_cache_and_invalidation(tmp_path, mk):
    p = mk("a", synth.music_like(44100, 4), 44100, 16)
    cache = tmp_path / "cache"
    key = spectrogram.cache_key("a.flac", p.stat().st_size, p.stat().st_mtime_ns)
    out = spectrogram.generate(p, cache, key, 600, 300)
    assert Image.open(out).size[1] == 300 + 2 * spectrogram.TOP_MARGIN
    mt = out.stat().st_mtime_ns
    assert spectrogram.generate(p, cache, key, 600, 300) == out and out.stat().st_mtime_ns == mt
    os.utime(p, ns=(1, 1))
    key2 = spectrogram.cache_key("a.flac", p.stat().st_size, p.stat().st_mtime_ns)
    assert key2 != key
    assert [f.name for f in cache.iterdir() if f.name.startswith(".")] == []


def test_spectrogram_concurrent_requests_share_one_render(tmp_path, mk, monkeypatch):
    p = mk("a", synth.music_like(44100, 4), 44100, 16)
    calls = []
    real = subprocess.Popen

    def counting(cmd, *a, **k):
        calls.append(cmd)
        return real(cmd, *a, **k)

    monkeypatch.setattr(spectrogram.subprocess, "Popen", counting)
    with ThreadPoolExecutor(8) as pool:
        outs = list(pool.map(lambda _: spectrogram.generate(p, tmp_path / "c", "k", 500, 250), range(8)))
    assert len(set(outs)) == 1 and len(calls) == 1
    assert Image.open(outs[0]).size[0] > 500
    assert not spectrogram._locks  # no leaked locks


def test_plot_box_matches_png_layout(tmp_path, mk):
    p = mk("a", synth.white(96000, 4) * 0.3, 96000, 24)
    out = spectrogram.generate(p, tmp_path / "c", "k", 1000, 500)
    im = np.asarray(Image.open(out).convert("RGB")).astype(int)
    sat = (im.max(2) - im.min(2)) > 60
    x, y, w, h = spectrogram.plot_box(96000, 1000, 500)
    assert sat[y : y + h, x : x + w].mean() > 0.9  # white noise fills the whole plot
    assert sat[: y - 2, x : x + w].mean() < 0.02  # nothing coloured above it


# ------------------------------------------------------------------ API / job


@pytest.fixture
def alib(settings: Settings, mk_flac_in):
    s = settings.source / "Acquisti"
    mk_flac_in(s / "Hires" / "01 a.flac", synth.normalize(synth.music_like(96000, 6), -3), 96000, 24, None)
    mk_flac_in(s / "Hires" / "02 b.flac", synth.normalize(synth.lowpass(synth.white(96000, 6), 96000, 20000), -6), 96000, 24, None)
    mk_flac_in(s / "Cd" / "01 c.flac", synth.normalize(synth.white(44100, 6), -6), 44100, 16, None)
    return s


@pytest.fixture
def mk_flac_in():
    def _w(path, x, sr, bits, pad):
        synth.write_flac(path, x, sr, bits, pad)
        f = FLAC(path)
        if f.tags is None:
            f.add_tags()
        f.tags["ALBUM"] = path.parent.name
        f.tags["TITLE"] = path.stem
        f.save()

    return _w


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    wait_loaded(client)


def wait_analysis(client, timeout=60):
    def done():
        st = client.get("/api/analysis").json()
        return st if not st["running"] and st["summary"]["running"] == 0 else None

    return wait_until(done, timeout, what="the analysis")


def tracks(client):
    return {t["filename"]: t for t in client.get("/api/tracks").json()["tracks"]}


def test_not_run_automatically_by_default(client, alib):
    open_ws(client)
    # the load hooks run in one go (the integrity check starts there): once it is done, the analysis one has been
    # evaluated too, so "nothing started" is a fact and not a guess after a fixed wait
    wait_until(lambda: not client.get("/api/integrity").json()["running"] and client.get("/api/integrity").json()["summary"]["pending"] == 0, 30, 0.05, "the load hooks")
    st = client.get("/api/analysis").json()
    assert not st["running"] and st["summary"]["done"] == 0
    assert all(t["analysis"]["status"] == "pending" for t in tracks(client).values())


def test_run_all_and_payloads(client, alib):
    open_ws(client)
    r = client.post("/api/analysis/run", json={"all": True})
    assert r.status_code == 202 and r.json()["queued"] == 3
    st = wait_analysis(client)
    assert st["summary"]["done"] == 3
    tr = tracks(client)
    assert tr["01 a.flac"]["analysis"]["data"]["verdict"] == "hires_ok"
    assert tr["02 b.flac"]["analysis"]["data"]["verdict"] == "upsampled"
    assert tr["01 c.flac"]["analysis"]["data"]["verdict"] == "cd_ok"
    albums = {a["name"]: a for a in client.get("/api/albums").json()}
    assert albums["Hires"]["analysis"]["worst"] == "upsampled"
    assert albums["Cd"]["analysis"]["majority"] == "cd_ok"


def test_run_selection_and_cache(client, alib):
    open_ws(client)
    tid = tracks(client)["01 c.flac"]["id"]
    assert client.post("/api/analysis/run", json={"track_ids": [tid]}).json()["queued"] == 1
    wait_analysis(client)
    mgr = client.app.state.analysis
    assert mgr.enqueue([tid], force=False) == 0  # cached
    assert mgr.enqueue([tid], force=True) == 1
    wait_analysis(client)
    assert client.post("/api/analysis/run", json={}).status_code == 400


def test_cache_invalidated_by_source_change(client, alib):
    open_ws(client)
    client.post("/api/analysis/run", json={"all": True})
    wait_analysis(client)
    p = alib / "Cd" / "01 c.flac"
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    mgr = client.app.state.analysis
    tid = tracks(client)["01 c.flac"]["id"]
    with Session(mgr.engine) as ses:
        assert mgr._cached_valid(ses.get(Track, tid)) is False
    assert mgr.enqueue([tid]) == 1
    wait_analysis(client)


def test_auto_analyze_setting(settings, alib):
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/settings/general").json()["auto_analyze"] is False
        c.put("/api/settings/general", json={"auto_analyze": True})
        assert c.get("/api/settings/general").json()["auto_analyze"] is True
        open_ws(c)
        # the automatic pass is queued by the post-load hook: it may not have started yet when
        # the workspace reports itself loaded, so wait for the result rather than for "idle"
        end = time.time() + 60
        while time.time() < end and c.get("/api/analysis").json()["summary"]["done"] < 3:
            time.sleep(0.05)
        assert wait_analysis(c)["summary"]["done"] == 3


def test_cancel_and_errors(settings, alib, tmp_path, monkeypatch):
    shim = tmp_path / "shim"
    shim.mkdir()
    pidfile = tmp_path / "pids"
    (shim / "ffmpeg").write_text(f'#!/bin/sh\necho $$ >> {pidfile}\nexec sleep 30\n')
    (shim / "ffmpeg").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}:{os.environ['PATH']}")
    with TestClient(create_app(settings)) as c:
        open_ws(c)
        c.post("/api/analysis/run", json={"all": True})
        for _ in range(100):
            if pidfile.exists():
                break
            time.sleep(0.05)
        assert c.post("/api/analysis/cancel").json()["cancelling"] is True
        st = wait_analysis(c, 10)
        assert st["summary"]["done"] == 0 and st["summary"]["pending"] == 3
        assert c.post("/api/analysis/run", json={"all": True}).json()["queued"] == 3


def test_missing_source_is_error(client, alib):
    open_ws(client)
    (alib / "Cd" / "01 c.flac").unlink()
    tid = tracks(client)["01 c.flac"]["id"]
    client.post("/api/analysis/run", json={"track_ids": [tid]})
    wait_analysis(client)
    a = tracks(client)["01 c.flac"]["analysis"]
    assert a["status"] == "error" and a["message"]


def test_spectrogram_endpoint(client, alib):
    open_ws(client)
    tid = tracks(client)["01 a.flac"]["id"]
    r = client.get(f"/api/tracks/{tid}/spectrogram?w=700&h=350")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["X-Plot-Box"].split(",")[2:] == ["700", "350"]
    assert r.headers["X-Nyquist"] == "48000"
    assert r.headers["X-FFT-Size"] == "700"
    assert r.headers["X-Spectrum-Floor"] == "-120"
    assert Image.open(__import__("io").BytesIO(r.content)).size[1] == 350 + 128
    assert client.get("/api/tracks/99999/spectrogram").status_code == 404
    big = client.get(f"/api/tracks/{tid}/spectrogram?w=99999&h=1")
    assert Image.open(__import__("io").BytesIO(big.content)).size[1] == 200 + 128


def test_spectrogram_concurrent_http(client, alib):
    open_ws(client)
    tid = tracks(client)["01 c.flac"]["id"]
    with ThreadPoolExecutor(6) as pool:
        rs = list(pool.map(lambda _: client.get(f"/api/tracks/{tid}/spectrogram?w=500&h=250"), range(6)))
    assert all(r.status_code == 200 for r in rs) and len({r.content for r in rs}) == 1
    d = Path(client.app.state.settings.spectrograms_dir)
    assert len(list(d.glob("*.png"))) == 1 and not list(d.glob(".*"))
