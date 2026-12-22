"""Confronto with Opus and AAC references (DESIGN 12.4-B): upload, browse, tags, covers, audio."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from conftest import txt
from fastapi.testclient import TestClient
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from test_compare import (
    by_title,
    flac_tags,
    lib,  # noqa: F401  (fixture)
    pattern_cover,
    run_compare,
    wait_done,
    wsc,  # noqa: F401  (fixture)
)

from flacflow.core import tags as T
from flacflow.core.compare import audio as audio_mod
from flacflow.core.compare import covercmp, fmt, tagscmp, verdict
from flacflow.core.compare.session import detect_format
from flacflow.core.export.images import PreparedImage
from flacflow.core.export.lossy_encoder import (
    atoms_to_tags,
    build_mp4_atoms,
    write_lossy,
)
from flacflow.core.export.profiles import OpusConfig
from flacflow.i18n import render
from flacflow.settings import Settings

COVER = pattern_cover()


def tag_dict(rows: list[tuple[str, str]]) -> T.Tags:
    out: T.Tags = {}
    for k, v in rows:
        out.setdefault(k, []).append(v)
    return out


def lossy_ref(src: Path, out: Path, codec: str, tags=None, cover: bytes | None = COVER,
              bitrate: int | None = None) -> Path:
    cfg = OpusConfig(codec=codec, bitrate=bitrate)
    t = tag_dict(tags if tags is not None else flac_tags(src.stem.split(" ", 1)[1], int(src.stem[:2])))
    img = PreparedImage(cover, "image/jpeg", 64, 64) if cover else None
    write_lossy(src, out, t, img, cfg, 44100, 2)
    return out


def old_dir(settings: Settings, name: str) -> Path:
    return settings.export_mp3 / name


# ------------------------------------------------------------------ detection and mapping


def test_detect_and_summaries(tmp_path: Path, lib: Path):  # noqa: F811
    src = sorted(lib.glob("*.flac"))[0]
    o = lossy_ref(src, tmp_path / "a.opus", "opus")
    a = lossy_ref(src, tmp_path / "a.m4a", "aac")
    assert detect_format(o) == "opus" and detect_format(a) == "aac"
    so, sa = fmt.opus_summary(o), fmt.aac_summary(a)
    assert so["channels"] == 2 and so["sample_rate"] == 48000 and so["pre_skip"] > 0
    assert 100 < so["avg_bitrate"] < 220  # VBR 160 kbps, tags and cover excluded
    assert sa["sample_rate"] == 44100 and 240 < sa["avg_bitrate"] < 270  # CBR 256 kbps
    junk = tmp_path / "x.opus"
    junk.write_bytes(b"OggS" + b"\0" * 200)
    with pytest.raises(Exception):  # noqa: B017, PT011
        detect_format(junk)


def test_mp4_atoms_roundtrip():
    tags = tag_dict([*flac_tags("Alpha", 1), ("TRACKTOTAL", "3"), ("REPLAYGAIN_TRACK_GAIN", "-6.00 dB"),
                     ("MY_TAG", "x"), ("ARTIST", "Second")])
    back = atoms_to_tags(build_mp4_atoms(tags))
    assert back["TRACKNUMBER"] == ["1/3"] and back["DISCNUMBER"] == ["1"]
    assert back["TITLE"] == ["Alpha"] and back["DATE"] == ["2020"] and back["ARTIST"] == ["Yuki", "Second"]
    assert back["REPLAYGAIN_TRACK_GAIN"] == ["-6.00 dB"] and back["MY_TAG"] == ["x"]
    assert "TRACKTOTAL" not in back  # folded into the trkn tuple


def test_tags_and_cover_read_back(tmp_path: Path, lib: Path):  # noqa: F811
    src = sorted(lib.glob("*.flac"))[0]
    for codec, name in (("opus", "a.opus"), ("aac", "a.m4a")):
        p = lossy_ref(src, tmp_path / name, codec)
        fr = tagscmp.read_tags(p, codec)["frames"]
        assert fr["TITLE"]["values"] == ["Alpha"] and fr["ARTIST"]["values"] == ["Yuki"]
        assert fr["TRACKNUMBER"]["values"][0].startswith("1") and "METADATA_BLOCK_PICTURE" not in fr
        c = covercmp.extract_cover(p, codec)
        assert c is not None and c["data"] == COVER and c["mime"] == "image/jpeg" and c["type"] == 3
        bare = lossy_ref(src, tmp_path / f"n.{name.split('.')[1]}", codec, cover=None)
        assert covercmp.extract_cover(bare, codec) is None
    assert OggOpus(tmp_path / "a.opus").tags.get("TITLE") == ["Alpha"] and MP4(tmp_path / "a.m4a").tags["covr"]


# ------------------------------------------------------------------ audio alignment


@pytest.mark.parametrize("codec,ext,rate", [("opus", "opus", 48000), ("aac", "m4a", 44100)])
def test_alignment_absorbs_priming_and_offset(tmp_path: Path, lib: Path, codec, ext, rate):  # noqa: F811
    src = sorted(lib.glob("*.flac"))[0]
    ours = lossy_ref(src, tmp_path / f"o.{ext}", codec)
    # a reference with 1500 samples of extra leading silence (an encoder that keeps its priming)
    delayed = tmp_path / "delayed.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-af", "adelay=1500S|1500S",
                    str(delayed)], check=True)  # fmt: skip
    ref = lossy_ref(delayed, tmp_path / f"r.{ext}", codec, tags=flac_tags("Alpha", 1))
    res = audio_mod.analyse_pcm(src, ref, ours, tmp_path / "w", 44100, 2)
    assert res["rate"] == 44100  # everything resampled to the common rate before the SNR
    assert abs(res["alignment"]["ref_lag"] - 1500) <= 16 and abs(res["alignment"]["ours_lag"]) <= 16
    m = res["metrics"]
    assert abs(m["snr_ref_db"] - m["snr_ours_db"]) < 1.0 and m["snr_ours_db"] > (0 if codec == "opus" else 10)  # Opus is not waveform-matching


# ------------------------------------------------------------------ verdict


def test_codec_tolerances():
    def audio(d_snr: float, d_lufs: float) -> dict:
        return {"metrics": {"snr_ref_db": 20.0, "snr_ours_db": 20.0 + d_snr}, "loudness": {
            "ref": {"lufs": -14.0, "true_peak_db": -1}, "ours": {"lufs": -14.0 + d_lufs, "true_peak_db": -1}}}

    assert len(verdict.audio_causes("mp3", audio(1.2, 0.0))) == 1  # 1.2 dB: out for MP3 (1.0)...
    assert verdict.audio_causes("aac", audio(1.2, 0.0)) == []  # ...within AAC (1.5)
    assert len(verdict.audio_causes("aac", audio(1.8, 0.0))) == 1
    assert verdict.audio_causes("opus", audio(1.8, 0.0)) == []  # Opus: 2.0 dB
    assert len(verdict.audio_causes("aac", audio(0.0, 0.25))) == 1 and verdict.audio_causes("opus", audio(0.0, 0.25)) == []
    assert verdict.CODEC_TOLERANCES["opus"][0] > verdict.CODEC_TOLERANCES["aac"][0] > verdict.SNR_TOLERANCE_DB


def test_bitrate_tolerance():
    a = {"kind": "opus", "channels": 2, "avg_bitrate": 160.0}
    ok = fmt.compare_format(a, {**a, "avg_bitrate": 170.0})
    assert fmt.critical_causes(ok) == []
    bad = fmt.compare_format(a, {**a, "avg_bitrate": 96.0})
    assert "bitrate medio diverso" in txt(fmt.critical_causes(bad)[0])


# ------------------------------------------------------------------ end to end


def test_e2e_opus_and_aac_references(wsc: TestClient, lib: Path, settings: Settings):  # noqa: F811
    d = old_dir(settings, "lossy")
    srcs = sorted(lib.glob("*.flac"))
    lossy_ref(srcs[0], d / "01 Alpha.opus", "opus")  # same everything
    lossy_ref(srcs[1], d / "02 Beta.m4a", "aac")
    lossy_ref(srcs[2], d / "03 Gamma.opus", "opus",
              tags=[(k, "Gamma (live)" if k == "TITLE" else v) for k, v in flac_tags("Gamma", 3)],
              cover=pattern_cover(True))  # tag and cover differences
    rep = run_compare(wsc, [str(d)])
    it = by_title(rep)
    assert it["Alpha"]["kind"] == "opus" and it["Alpha"]["verdict"]["verdict"] == "equivalent", it["Alpha"]["verdict"]
    assert it["Alpha"]["audio"]["delta_snr_db"] == 0 and it["Alpha"]["cover"]["status"] == "identical"
    assert it["Beta"]["kind"] == "aac" and it["Beta"]["verdict"]["verdict"] == "equivalent", it["Beta"]["verdict"]
    g = it["Gamma"]["verdict"]
    assert g["verdict"] == "metadata_differences" and "tag diversi" in txt(g["metadata_causes"])
    assert g["audio"] == "same" and g["metadata"] == "different"
    assert "copertina diversa" in txt(g["metadata_causes"])
    assert rep["thresholds"]["snr_tolerance_opus_db"] == 2.0
    rid = it["Gamma"]["ref_id"]
    assert wsc.get(f"/api/compare/session/references/{rid}/cover?side=ours").headers["content-type"] == "image/jpeg"
    assert wsc.get(f"/api/compare/session/references/{rid}/cover?side=ref").status_code == 200


def test_e2e_lower_bitrate_opus_and_codec_mismatch_profile(wsc: TestClient, lib: Path, settings: Settings):  # noqa: F811
    d = old_dir(settings, "lossy2")
    src = sorted(lib.glob("*.flac"))[0]
    lossy_ref(src, d / "01 Alpha.opus", "opus", bitrate=32)
    # the seeded profile has the default (Opus) codec: an AAC reference is compared as AAC
    lossy_ref(sorted(lib.glob("*.flac"))[1], d / "02 Beta.m4a", "aac", bitrate=96)
    rep = run_compare(wsc, [str(d)])
    it = by_title(rep)
    assert it["Alpha"]["verdict"]["verdict"] == "audio_differences"
    assert any("bitrate medio diverso" in c for c in txt(it["Alpha"]["verdict"]["audio_causes"]))
    assert it["Beta"]["verdict"]["verdict"] == "audio_differences"
    assert it["Beta"]["format"]["ours"]["avg_bitrate"] > 200  # AAC default CBR 256


def test_upload_and_browse_accept_opus_and_aac(wsc: TestClient, lib: Path, settings: Settings, tmp_path: Path):  # noqa: F811
    src = sorted(lib.glob("*.flac"))[0]
    o = lossy_ref(src, tmp_path / "01 Alpha.opus", "opus")
    a = lossy_ref(sorted(lib.glob("*.flac"))[1], tmp_path / "02 Beta.m4a", "aac")
    r = wsc.post("/api/compare/session/references/upload",
                 files=[("files", ("01 Alpha.opus", o.read_bytes(), "audio/ogg")),
                        ("files", ("02 Beta.m4a", a.read_bytes(), "audio/mp4")),
                        ("files", ("bad.opus", b"nope" * 100, "audio/ogg")),
                        ("files", ("x.ogg", b"hello", "audio/ogg"))])  # fmt: skip
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["added"] == 2 and {e["name"] for e in body["errors"]} == {"bad.opus", "x.ogg"}
    st = wsc.get("/api/compare/session").json()
    assert {x["format"] for x in st["refs"]} == {"opus", "aac"} and all(x["included"] for x in st["refs"])
    assert wsc.post("/api/compare/session/run", json={}).status_code == 202
    assert wait_done(wsc)["status"] == "done"
    items = wsc.get("/api/compare/session/report").json()["items"]
    assert [i["verdict"]["verdict"] for i in items] == ["equivalent", "equivalent"]
    # browsing an export folder lists the new extensions
    d = old_dir(settings, "b")
    d.mkdir(parents=True, exist_ok=True)
    (d / "a.opus").write_bytes(o.read_bytes())
    (d / "b.m4a").write_bytes(a.read_bytes())
    (d / "c.ogg").write_bytes(b"x")
    names = {e["name"] for e in wsc.get("/api/compare/browse", params={"path": str(d)}).json()["entries"]}
    assert names == {"a.opus", "b.m4a"}


def test_better_fidelity_is_an_improvement_not_a_difference():
    def audio(d_snr: float, d_lufs: float = 0.0) -> dict:
        return {"metrics": {"snr_ref_db": 20.0, "snr_ours_db": 20.0 + d_snr}, "loudness": {
            "ref": {"lufs": -14.0, "true_peak_db": -1}, "ours": {"lufs": -14.0 + d_lufs, "true_peak_db": -1}}}

    ok_fmt = {"kind": "mp3", "rows": []}
    ok_tags = {"counts": {}, "ref": {"id3v1": None, "apev2": None, "version": "2.3"},
               "ours": {"id3v1": None, "apev2": None, "version": "2.3"}}
    cover = {"status": "identical"}
    better = verdict.decide("mp3", ok_fmt, ok_tags, cover, audio(33.0))
    assert better["verdict"] == "audio_better"
    assert "più fedele alla sorgente" in render(better["audio_causes"][0], "it")
    assert "closer to the source" in render(better["audio_causes"][0], "en")
    assert verdict.decide("mp3", ok_fmt, ok_tags, cover, audio(0.8))["audio"] == "same"
    worse = verdict.decide("mp3", ok_fmt, ok_tags, cover, audio(-5.0))
    assert worse["verdict"] == "audio_differences" and "peggiore" in txt(worse["audio_causes"][0])
    both = verdict.decide("mp3", ok_fmt, ok_tags, cover, audio(33.0, 0.5))  # louder as well: still a difference
    assert both["verdict"] == "audio_differences"
    assert verdict.album_summary([{"verdict": better}])["counts"]["audio_better"] == 1
    # the two axes stay separate: better audio with different tags is still "better" on the audio axis
    meta_tags = {**ok_tags, "counts": {"different": 1}}
    better_meta = verdict.decide("mp3", ok_fmt, meta_tags, {"status": "different"}, audio(33.0))
    assert (better["audio"], better["metadata"]) == ("better", "same")
    assert (worse["audio"], both["audio"]) == ("different", "different")
    assert better_meta["audio"] == "better" and better_meta["metadata"] == "different"
    summ = verdict.album_summary([{"verdict": better}, {"verdict": better_meta}, {"verdict": worse}, {"verdict": {"verdict": "error"}}])
    assert summ["audio_counts"] == {"better": 2, "same": 0, "different": 1, "error": 1}
    assert summ["metadata_counts"] == {"same": 2, "different": 1}
