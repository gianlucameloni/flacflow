"""ReplayGain (DESIGN 12.3): known-loudness signals, album concat, cache, tags, verification."""

from __future__ import annotations

import re
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from synth import write_flac
from test_export import open_ws, plan, run_export, std_profile, wait_run

from flacflow.core import replaygain as rg
from flacflow.core.export.flac_writer import Cancelled

RG_FLAC = ("REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK", "REPLAYGAIN_ALBUM_GAIN", "REPLAYGAIN_ALBUM_PEAK")


def sine(db: float, seconds: float, sr: int = 44100, freq: float = 1000.0, ch: int = 2) -> np.ndarray:
    t = np.arange(int(sr * seconds)) / sr
    x = 10 ** (db / 20) * np.sin(2 * np.pi * freq * t)
    return np.stack([x] * ch, axis=1)


def ffmpeg_summary(*paths: Path) -> tuple[float, float]:
    """Independent reference: the printed ebur128 summary of the files concatenated (I, true peak
    dBFS), 1 decimal. Uses the concat filter on the normalised format when there is more than one."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats"]
    for p in paths:
        cmd += ["-i", str(p)]
    n = len(paths)
    graph = "".join(f"[{i}:a]aformat=sample_rates=44100:channel_layouts=stereo[c{i}];" for i in range(n))
    graph += "".join(f"[c{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1,ebur128=peak=true:framelog=quiet"
    r = subprocess.run([*cmd, "-filter_complex", graph, "-f", "null", "-"], capture_output=True, text=True)
    i = float(re.search(r"I:\s+(-?[\d.]+) LUFS", r.stderr).group(1))
    peak = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", r.stderr).group(1))
    return i, peak


@pytest.fixture
def lib(settings, make_flac) -> Path:
    s = settings.source / "Acquisti"
    tags = lambda album, n, title: [  # noqa: E731
        ("ARTIST", "A"), ("ALBUM", album), ("TITLE", title), ("TRACKNUMBER", str(n)),
    ]
    # Loud: two tracks of very different loudness
    write_flac(s / "Loud" / "01.flac", sine(-10, 5), 44100, bits=16)
    write_flac(s / "Loud" / "02.flac", sine(-30, 20), 44100, bits=16)
    # Mixed rates / channels
    write_flac(s / "Mixed" / "01.flac", sine(-20, 4, 44100), 44100, bits=16)
    write_flac(s / "Mixed" / "02.flac", sine(-20, 4, 48000), 48000, bits=24)
    write_flac(s / "Mixed" / "03.flac", sine(-20, 4, 44100, ch=1), 44100, bits=16)
    # Silent track in an album
    write_flac(s / "Quiet" / "01.flac", sine(-14, 4), 44100, bits=16)
    write_flac(s / "Quiet" / "02.flac", np.zeros((44100 * 3, 2)), 44100, bits=16)
    from mutagen.flac import FLAC as F

    for album in ("Loud", "Mixed", "Quiet"):
        for f in sorted((s / album).glob("*.flac")):
            fl = F(f)
            del fl.tags[:]
            for k, v in tags(album, int(f.stem), f"{album} {f.stem}"):
                fl.tags.append((k, v))
            fl.save()
    return s


def set_rg(client: TestClient, flac: str = "off", mp3: str = "off", id3: str | None = None) -> dict:
    prof = std_profile(client)
    body = {"name": "RG", "flac": {**prof["flac"], "replaygain": flac}, "mp3": {**prof["mp3"], "replaygain": mp3}}
    if id3:
        enc = client.post(
            "/api/encoder-profiles",
            json={"name": f"e{id3}", "mode": "vbr", "vbr_quality": 6, "id3_version": id3},
        ).json()
        body["mp3"]["encoder_profile_id"] = enc["id"]
    r = client.post("/api/export-profiles", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def album_id(client: TestClient, name: str) -> int:
    return next(a["id"] for a in client.get("/api/albums").json() if a["folder_rel"].endswith(name))


def export(client: TestClient, profile: dict, dests, albums: list[str], **kw) -> dict:
    ids = [album_id(client, a) for a in albums]
    pl = plan(client, dests, ids, profile=profile)
    assert pl["error_count"] == 0, [i["errors"] for i in pl["items"] if i["errors"]]
    return run_export(client, pl, "overwrite", **kw)


def flac_out(settings, album: str) -> list[Path]:
    return sorted(p for p in settings.export_flac.rglob("*.flac") if album in str(p))


def num(s: str) -> float:
    return float(s.split()[0])


# ------------------------------------------------------------------ measurement


def test_track_values_match_ffmpeg(tmp_path):
    f = write_flac(tmp_path / "s.flac", sine(-20, 10), 44100, bits=24)
    m = rg.measure_track(f)
    ref_i, ref_peak = ffmpeg_summary(f)
    assert abs(m["i"] - ref_i) < 0.06
    assert abs(rg.gain_db(m["i"]) - (-18 - ref_i)) < 0.06
    assert abs(m["peak"] - 0.1) < 0.002  # -20 dBFS
    assert abs(20 * np.log10(m["peak"]) - ref_peak) < 0.1
    assert rg.format_gain(-3.214) == "-3.21 dB" and rg.format_peak(0.1) == "0.100000"


def test_silence_is_flagged(tmp_path):
    f = write_flac(tmp_path / "z.flac", np.zeros((44100 * 2, 2)), 44100, bits=16)
    m = rg.measure_track(f)
    assert m["i"] is None and rg.is_silent(m["i"], m["peak"])


def test_album_is_concat_not_mean_of_tracks(lib, tmp_path):
    a, b = lib / "Loud" / "01.flac", lib / "Loud" / "02.flac"
    ia, ib = rg.measure_track(a)["i"], rg.measure_track(b)["i"]
    mean_gain = np.mean([rg.gain_db(ia), rg.gain_db(ib)])
    album_i = rg.measure_album([a, b], 44100, 2)["i"]
    ref_i, _ = ffmpeg_summary(a, b)
    assert abs(album_i - ref_i) < 0.06
    assert abs(rg.gain_db(album_i) - mean_gain) > 3  # the loud short track dominates the concat


# ------------------------------------------------------------------ export


def test_off_keeps_overlay_tags(client, lib, settings):
    f = lib / "Loud" / "01.flac"
    fl = FLAC(f)
    fl.tags.append(("replaygain_track_gain", "+1.00 dB"))
    fl.save()
    open_ws(client)
    run = export(client, std_profile(client), ("flac",), ["Loud"])
    assert run["totals"]["verified"] == 2 and run["replaygain"] is None
    out = FLAC(flac_out(settings, "Loud")[0])
    assert out.tags["replaygain_track_gain"] == ["+1.00 dB"]


def test_album_mode_flac_and_mp3_values_and_verify(client, lib, settings):
    f = lib / "Loud" / "01.flac"
    fl = FLAC(f)  # stale values of every kind, with odd casing
    for k, v in [("replaygain_album_gain", "9.99 dB"), ("ReplayGain_Reference_Loudness", "89 dB"),
                 ("REPLAYGAIN_TRACK_PEAK", "0.5")]:
        fl.tags.append((k, v))
    fl.save()
    open_ws(client)
    prof = set_rg(client, "album", "album")
    run = export(client, prof, ("flac", "mp3"), ["Loud"])
    assert run["status"] == "done" and run["totals"]["verified"] == 4, run
    assert run["totals"]["verify_failed"] == 0

    ia, ib = (rg.measure_track(lib / "Loud" / n)["i"] for n in ("01.flac", "02.flac"))
    ref_album, _ = ffmpeg_summary(lib / "Loud" / "01.flac", lib / "Loud" / "02.flac")
    out = flac_out(settings, "Loud")
    assert len(out) == 2
    t1, t2 = FLAC(out[0]).tags, FLAC(out[1]).tags
    assert abs(num(t1["REPLAYGAIN_TRACK_GAIN"][0]) - (-18 - ia)) < 0.01
    assert abs(num(t2["REPLAYGAIN_TRACK_GAIN"][0]) - (-18 - ib)) < 0.01
    assert abs(num(t1["REPLAYGAIN_ALBUM_GAIN"][0]) - (-18 - ref_album)) < 0.06
    assert t1["REPLAYGAIN_ALBUM_GAIN"] == t2["REPLAYGAIN_ALBUM_GAIN"]
    assert t1["REPLAYGAIN_ALBUM_PEAK"] == t2["REPLAYGAIN_ALBUM_PEAK"]
    assert abs(float(t1["REPLAYGAIN_ALBUM_PEAK"][0]) - 10 ** (-10 / 20)) < 0.003
    assert re.fullmatch(r"-?\d+\.\d\d dB", t1["REPLAYGAIN_TRACK_GAIN"][0])
    assert re.fullmatch(r"\d\.\d{6}", t1["REPLAYGAIN_TRACK_PEAK"][0])
    keys = {k.upper() for k in t1.keys()}  # noqa: SIM118
    assert "REPLAYGAIN_REFERENCE_LOUDNESS" not in keys
    assert len([k for k in t1.keys() if k.upper().startswith("REPLAYGAIN")]) == 4  # no duplicates  # noqa: SIM118
    # the audio is untouched
    assert FLAC(out[0]).info.md5_signature == FLAC(lib / "Loud" / "01.flac").info.md5_signature

    mp3s = sorted(settings.export_mp3.rglob("*.mp3"))
    id3 = ID3(mp3s[0])
    assert id3["TXXX:REPLAYGAIN_TRACK_GAIN"].text == t1["REPLAYGAIN_TRACK_GAIN"]
    assert id3["TXXX:REPLAYGAIN_ALBUM_PEAK"].text == t1["REPLAYGAIN_ALBUM_PEAK"]
    assert id3.version == (2, 4, 0)

    # report
    rep = run["replaygain"]["albums"][0]
    assert rep["mode"] == "album" and rep["tracks"] == 2
    assert rep["track_gain_min"] <= rep["track_gain_max"] and rep["album_gain"] is not None


def test_track_mode_drops_album_keys_and_id3v23(client, lib, settings):
    f = lib / "Loud" / "01.flac"
    fl = FLAC(f)
    fl.tags.append(("REPLAYGAIN_ALBUM_GAIN", "1.00 dB"))
    fl.tags.append(("REPLAYGAIN_ALBUM_PEAK", "0.9"))
    fl.save()
    open_ws(client)
    prof = set_rg(client, "track", "track", id3="2.3")
    run = export(client, prof, ("flac", "mp3"), ["Loud"])
    assert run["totals"]["verified"] == 4, run
    t = FLAC(flac_out(settings, "Loud")[0]).tags
    assert "REPLAYGAIN_TRACK_GAIN" in t and not any("REPLAYGAIN_ALBUM" in k.upper() for k in t.keys())  # noqa: SIM118
    id3 = ID3(sorted(settings.export_mp3.rglob("*.mp3"))[0])
    assert id3.version == (2, 3, 0)
    assert id3["TXXX:REPLAYGAIN_TRACK_GAIN"].text == t["REPLAYGAIN_TRACK_GAIN"]
    assert not [k for k in id3 if "ALBUM_GAIN" in k]


def test_mixed_rates_and_silent_track(client, lib, settings):
    open_ws(client)
    prof = set_rg(client, "album", "off")
    run = export(client, prof, ("flac",), ["Mixed", "Quiet"])
    assert run["totals"]["verified"] == 5, run
    mixed = flac_out(settings, "Mixed")
    tags = [FLAC(p).tags for p in mixed]
    assert len({t["REPLAYGAIN_ALBUM_GAIN"][0] for t in tags}) == 1
    # direct measurement of the same sequence at the album's common format (44.1 kHz stereo)
    ref, _ = ffmpeg_summary(*(lib / "Mixed" / f"0{n}.flac" for n in (1, 2, 3)))
    assert abs(num(tags[0]["REPLAYGAIN_ALBUM_GAIN"][0]) - (-18 - ref)) < 0.15
    # Quiet: silent track gets no tags (and a warning), the other has track values only
    q = flac_out(settings, "Quiet")
    q1, q2 = FLAC(q[0]).tags, FLAC(q[1]).tags
    assert "REPLAYGAIN_TRACK_GAIN" in q1
    assert not any(k.upper().startswith("REPLAYGAIN") for k in q2.keys())  # noqa: SIM118
    warns = run["replaygain"]["warnings"]
    assert any("silenzios" in w and "02.flac" in w for w in warns), warns


def test_cache_reuse_and_invalidation(client, lib, settings, monkeypatch):
    calls = []
    real = rg.run_ffmpeg

    def counting(cmd, registry, cancel):
        calls.append(cmd)
        return real(cmd, registry, cancel)

    monkeypatch.setattr(rg, "run_ffmpeg", counting)
    open_ws(client)
    prof = set_rg(client, "album", "album")
    export(client, prof, ("flac", "mp3"), ["Loud"])
    assert len(calls) == 3  # 2 tracks + 1 album, once for both destinations
    calls.clear()
    export(client, prof, ("flac", "mp3"), ["Loud"])
    assert calls == []
    # a changed source (mtime) is measured again -- the workspace refuses stale sources, so the
    # cache is checked directly with the calculator
    f = lib / "Loud" / "01.flac"
    st = f.stat()
    import os

    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    from flacflow.core.export.mp3_encoder import ProcessRegistry
    from flacflow.core.procgate import ProcessGate

    eng = client.app.state.exporter.engine
    calc = rg.ReplayGainCalculator(eng, ProcessGate(2), ProcessRegistry(), threading.Event())
    srcs = [rg.RGSource(i, f"Acquisti/Loud/0{i}.flac", lib / "Loud" / f"0{i}.flac", 44100, 2) for i in (1, 2)]
    req = rg.AlbumRequest(1, "x", srcs, {1, 2}, True)
    assert calc.count_work([req]) == 2  # track 1 and the album; track 2 is still cached


def test_cancel_during_stage(client, lib, settings, monkeypatch):
    started = threading.Event()

    def slow(cmd, registry, cancel):
        started.set()
        while not cancel.is_set():
            time.sleep(0.02)
        raise Cancelled

    monkeypatch.setattr(rg, "run_ffmpeg", slow)
    open_ws(client)
    prof = set_rg(client, "album", "off")
    ids = [album_id(client, "Loud")]
    pl = plan(client, ("flac",), ids, profile=prof)
    run = run_export(client, pl, "overwrite", wait=False)
    assert started.wait(10)
    prog = client.get(f"/api/export/runs/{run['id']}").json()
    assert prog["rg_progress"]["active"] and prog["rg_progress"]["total"] >= 1
    assert client.post(f"/api/export/runs/{run['id']}/cancel").status_code == 200
    final = wait_run(client, run["id"])
    assert final["status"] == "cancelled" and final["totals"]["pending"] == 0
    assert not flac_out(settings, "Loud")


def test_plan_note_and_defaults(client, lib):
    open_ws(client)
    assert std_profile(client)["flac"]["replaygain"] == "off"
    prof = set_rg(client, "album", "track")
    pl = plan(client, ("flac", "mp3"), None, profile=prof)
    notes = [w for w in pl["warnings"] if "ReplayGain" in w]
    assert len(notes) == 2 and "traccia + album" in notes[0] and "MP3" in notes[1]
    assert client.post("/api/export-profiles", json={**prof, "name": "x", "flac": {**prof["flac"], "replaygain": "zz"}}).status_code == 422
