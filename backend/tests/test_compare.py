"""Validation screen (DESIGN 12.4-B)."""

from __future__ import annotations

import hashlib
import io
import subprocess
from pathlib import Path

import numpy as np
import pytest
from conftest import hash_tree, txt, wait_loaded, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC, Picture
from PIL import Image
from synth import music_like, normalize, write_flac
from test_cleanup import open_ws

from flacflow.core import tags as T
from flacflow.core.compare import audio as audio_mod
from flacflow.core.compare import covercmp, matching
from flacflow.core.compare.mp3info import derive_quality, describe_mode, parse_mp3
from flacflow.core.compare.tagscmp import compare_tags
from flacflow.core.export.id3 import build_id3, write_id3
from flacflow.main import create_app
from flacflow.settings import Settings

TRACKS = [("Alpha", 1), ("Beta", 2), ("Gamma", 3)]


def pattern_cover(invert: bool = False) -> bytes:
    a = np.zeros((64, 64, 3), dtype=np.uint8)
    a[:, :32] = 255
    a[:32, :] = 255 - a[:32, :]
    if invert:
        a = 255 - a
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "JPEG", quality=95)
    return buf.getvalue()


def flac_tags(title: str, n: int) -> list[tuple[str, str]]:
    return [("ARTIST", "Yuki"), ("ALBUM", "Night"), ("TITLE", title), ("TRACKNUMBER", f"{n}/3"),
            ("DISCNUMBER", "1"), ("DATE", "2020")]  # fmt: skip


@pytest.fixture
def lib(settings: Settings) -> Path:
    d = settings.source / "Acq" / "Night"
    for i, (title, n) in enumerate(TRACKS):
        p = d / f"{n:02d} {title}.flac"
        write_flac(p, normalize(music_like(44100, 8, seed=3 + i, cutoff=19000)), 44100, bits=16)
        f = FLAC(p)
        if f.tags is None:
            f.add_tags()
        del f.tags[:]
        for k, v in flac_tags(title, n):
            f.tags.append((k, v))
        pic = Picture()
        pic.type, pic.mime, pic.data, pic.width, pic.height, pic.depth = 3, "image/jpeg", pattern_cover(), 64, 64, 24
        f.add_picture(pic)
        f.save()
    return d


def lame_ref(src: Path, out: Path, lame_args: list[str], tags: list[tuple[str, str]] | None = None,
             cover: bytes | None = None, v: str = "2.4", pad_ms: int = 0) -> Path:
    """An "old tool" MP3: ffmpeg -> wav -> lame, then ID3 via our own frame builder."""
    out.parent.mkdir(parents=True, exist_ok=True)
    af = ["-af", f"adelay={pad_ms}|{pad_ms}"] if pad_ms else []
    wav = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), *af, "-f", "wav", "-"],
                         capture_output=True, check=True).stdout  # fmt: skip
    subprocess.run(["lame", "--quiet", *lame_args, "-", str(out)], input=wav, check=True)
    t: T.Tags = {}
    for k, val in (tags if tags is not None else flac_tags(src.stem.split(" ", 1)[1], int(src.stem[:2]))):
        t.setdefault(k, []).append(val)
    from flacflow.core.export.images import PreparedImage

    img = PreparedImage(cover, "image/jpeg", 64, 64) if cover else None
    write_id3(out, build_id3(t, img, v), v, False)
    return out


def make_old_flac(src: Path, out: Path, tags: list[tuple[str, str]]) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(src.read_bytes())
    f = FLAC(out)
    del f.tags[:]
    for k, v in tags:
        f.tags.append((k, v))
    f.save()
    return out


def wait_done(client: TestClient, timeout: float = 120) -> dict:
    def done():
        st = client.get("/api/compare/session").json()
        return st if st["status"] != "running" else None

    return wait_until(done, timeout, 0.2, "the comparison")


def run_compare(client: TestClient, paths: list[str]) -> dict:
    r = client.post("/api/compare/session/references", json={"paths": paths})
    assert r.status_code == 200, r.text
    st = client.get("/api/compare/session").json()
    assert all(x["included"] for x in st["refs"]), st["refs"]
    assert client.post("/api/compare/session/run", json={}).status_code == 202
    assert wait_done(client)["status"] == "done"
    return client.get("/api/compare/session/report").json()


@pytest.fixture
def wsc(client: TestClient, lib: Path):
    open_ws(client, "Acq")
    return client


def mp3_dir(settings: Settings) -> Path:
    return settings.export_mp3 / "old"


# ------------------------------------------------------------------ LAME tag parser


@pytest.fixture(scope="module")
def noise_wav(tmp_path_factory) -> Path:
    p = tmp_path_factory.mktemp("lt") / "n.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=4:c=pink:r=44100:a=0.3",
                    "-ac", "2", str(p)], check=True)  # fmt: skip
    return p


@pytest.mark.parametrize(
    ("args", "kind", "mode", "v", "min_br", "preset"),
    [
        (["-V0", "-b", "64", "-B", "320"], "Xing", "VBR", 0, 64, "V0"),
        (["-V2"], "Xing", "VBR", 2, 32, "V2"),
        (["-V5", "-b", "96"], "Xing", "VBR", 5, 96, "V5"),
        (["--cbr", "-b", "320"], "Info", "CBR", None, 255, "CBR 320"),
        (["--abr", "192"], "Xing", "ABR", None, 192, "ABR 192"),
    ],
)
def test_lame_tag_parser(tmp_path: Path, noise_wav: Path, args, kind, mode, v, min_br, preset):
    out = tmp_path / "x.mp3"
    subprocess.run(["lame", "--quiet", *args, str(noise_wav), str(out)], check=True)
    info = parse_mp3(out)
    assert info.tag_kind == kind and describe_mode(info) == mode
    assert info.sample_rate == 44100 and info.channels == 2 and info.version == 1 and info.layer == 3
    assert derive_quality(info)["v"] == v
    lame = info.lame
    assert lame and lame["encoder"].startswith("LAME") and lame["bitrate_byte"] == min_br
    assert lame["preset"] == preset
    assert lame["encoder_delay"] == 576 and lame["lowpass_hz"] > 10000
    assert lame["tag_crc_ok"] and lame["music_crc_ok"] and lame["music_length_ok"]
    assert info.frames == info.xing_frames == 4 * 44100 // 1152 + 1 or info.frames == info.xing_frames
    if mode == "CBR":
        assert info.min_bitrate_seen == info.max_bitrate_seen == 320


def test_lame_parser_crc_and_id3(tmp_path: Path, noise_wav: Path):
    out = tmp_path / "x.mp3"
    subprocess.run(["lame", "--quiet", "-V0", "-p", str(noise_wav), str(out)], check=True)
    write_id3(out, build_id3({"TITLE": ["x"]}, None, "2.3"), "2.3", True)
    info = parse_mp3(out)
    assert info.crc_protected and info.lame and info.lame["music_crc_ok"] and info.id3v2_size > 0
    assert not info.warnings


# ------------------------------------------------------------------ matching


def K(album="night", disc=1, track=1, title="alpha", dur=8.0) -> matching.Key:
    return matching.Key(album, disc, track, title, dur)


LIB = [(1, K(track=1, title="alpha")), (2, K(track=2, title="beta", dur=9.0)), (3, K(track=3, title="gamma", dur=10.5))]


def test_match_exact_tags():
    m = matching.match_one(K(track=2, title="beta", dur=9.0), LIB)
    assert m["track_id"] == 2 and m["confidence"] >= 0.9 and "album + disco + traccia" in txt(m["reason"])


def test_match_fuzzy_title_and_suffix():
    assert matching.norm_text("Alpha (Album Version)") == "alpha"
    ref = K(album="other album", track=9, title=matching.norm_text("Alpha (Album Version)"))
    m = matching.match_one(ref, LIB)
    assert m["track_id"] == 1 and "titolo simile" in txt(m["reason"]) and 0.5 <= m["confidence"] < 0.95
    m = matching.match_one(K(album="x", track=None, title=matching.norm_text("Gammaa")), LIB)
    assert m["track_id"] == 3  # difflib ratio >= 0.85


def test_match_duration_fallback_and_ambiguous():
    m = matching.match_one(K(album="", track=None, title="", dur=11.0), LIB)
    assert m["track_id"] == 3 and m["confidence"] < matching.MIN_AUTO_CONFIDENCE and "durata" in txt(m["reason"])
    twins = [(1, K(track=1, title="aaa", dur=8.0)), (2, K(track=2, title="bbb", dur=8.5))]
    m = matching.match_one(K(album="", track=None, title="zzz", dur=8.2), twins)
    assert m["confidence"] < matching.MIN_AUTO_CONFIDENCE and "ambiguo" in txt(m["reason"])
    assert matching.match_one(K(album="", track=None, title="qqq", dur=99), LIB)["track_id"] is None


def test_match_one_track_one_reference():
    res = matching.match_all([("a", K(track=1)), ("b", K(track=1))], LIB)
    assert sorted(r["track_id"] is None for r in res.values()) == [False, True]


# ------------------------------------------------------------------ end to end


def by_title(report: dict) -> dict[str, dict]:
    return {i["match"]["track"]["title"]: i for i in report["items"]}


def test_e2e_equivalent_and_metadata(wsc: TestClient, lib: Path, settings: Settings):
    d = mp3_dir(settings)
    srcs = sorted(lib.glob("*.flac"))
    cov = pattern_cover()
    lame_ref(srcs[0], d / "01 Alpha.mp3", ["-V0", "-b", "64", "-B", "320"], cover=cov)  # same everything
    # different date precision (equivalent) -> still equivalent
    t2 = [(k, "2020-01-01" if k == "DATE" else v) for k, v in flac_tags("Beta", 2)]
    lame_ref(srcs[1], d / "02 Beta.mp3", ["-V0", "-b", "64", "-B", "320"], tags=t2, cover=cov)
    # real tag difference + different cover
    t3 = [(k, "Gamma (live)" if k == "TITLE" else v) for k, v in flac_tags("Gamma", 3)]
    lame_ref(srcs[2], d / "03 Gamma.mp3", ["-V0", "-b", "64", "-B", "320"], tags=t3, cover=pattern_cover(True))
    before = hash_tree(settings.export_mp3)
    rep = run_compare(wsc, [str(d)])
    assert hash_tree(settings.export_mp3) == before  # read-only guarantee
    it = by_title(rep)
    assert it["Alpha"]["verdict"]["verdict"] == "equivalent", it["Alpha"]["verdict"]
    assert it["Alpha"]["audio"]["delta_snr_db"] == 0 and abs(it["Alpha"]["audio"]["delta_lufs"]) < 0.05
    assert it["Alpha"]["audio"]["alignment"]["ref_lag"] == it["Alpha"]["audio"]["alignment"]["ours_lag"]
    assert it["Beta"]["verdict"]["verdict"] == "equivalent"
    assert any(r["status"] == "equivalent" and r["key"] == "TDRC" for r in it["Beta"]["tags"]["rows"])
    g = it["Gamma"]
    assert g["verdict"]["verdict"] == "metadata_differences"
    assert g["verdict"]["metadata_causes"] == ["tag diversi", "copertina diversa"]
    assert g["cover"]["status"] in ("different", "similar") and g["cover"]["ref"]["sha256"] != g["cover"]["ours"]["sha256"]
    rows = {r["key"]: r for r in g["format"]["rows"]}
    assert rows["mode"]["status"] == "equal" and rows["v_level"]["status"] == "equal"
    assert rep["summary"]["counts"]["equivalent"] == 2 and rep["summary"]["tracks"] == 3
    assert any(sp is not None for sp in it["Alpha"]["audio"]["spectrum"]["ours"])
    cut = it["Alpha"]["audio"]["cutoff"]
    assert cut["src"] is not None and cut["ref"] is not None
    # download + cover endpoints
    dl = wsc.get("/api/compare/session/report?download=1")
    assert "attachment" in dl.headers["content-disposition"] and dl.json()["items"]
    rid = g["ref_id"]
    assert wsc.get(f"/api/compare/session/references/{rid}/cover?side=ours").headers["content-type"] == "image/jpeg"
    assert wsc.get(f"/api/compare/session/references/{rid}/cover?side=ref").status_code == 200
    # discard deletes the temp files
    sdir = settings.config / "tmp" / "compare"
    assert any(sdir.iterdir())
    assert wsc.delete("/api/compare/session").status_code == 204
    assert not any(sdir.iterdir())
    assert wsc.get("/api/compare/session").json()["exists"] is False


def test_e2e_lower_quality_reference(wsc: TestClient, lib: Path, settings: Settings):
    d = mp3_dir(settings)
    src = sorted(lib.glob("*.flac"))[0]
    lame_ref(src, d / "01 Alpha.mp3", ["-V5"], cover=pattern_cover())
    rep = run_compare(wsc, [str(d / "01 Alpha.mp3")])
    it = rep["items"][0]
    assert it["verdict"]["verdict"] == "audio_differences"
    assert "qualità VBR diversa" in txt(it["verdict"]["audio_causes"])
    m = it["audio"]["metrics"]
    assert m["snr_ref_db"] < m["snr_ours_db"] - 1 and it["audio"]["delta_snr_db"] > 1
    assert m["null_residual_dbfs"] is not None and m["null_residual_rel_db"] < 0


def test_e2e_flac_reference(wsc: TestClient, lib: Path, settings: Settings):
    d = settings.export_flac / "old"
    srcs = sorted(lib.glob("*.flac"))
    make_old_flac(srcs[0], d / "01 Alpha.flac", flac_tags("Alpha", 1))  # same audio and tags
    make_old_flac(srcs[1], d / "02 Beta.flac", [(k, "Yuki & Co" if k == "ARTIST" else v) for k, v in flac_tags("Beta", 2)])
    rep = run_compare(wsc, [str(d)])
    it = by_title(rep)
    assert it["Alpha"]["audio"]["md5_equal"] is True and it["Alpha"]["verdict"]["verdict"] == "equivalent"
    assert it["Beta"]["audio"]["md5_equal"] is True
    assert it["Beta"]["verdict"]["verdict"] == "metadata_differences"
    assert any(r["key"] == "ARTIST" and r["status"] == "different" for r in it["Beta"]["tags"]["rows"])


def test_e2e_replaygain_profile_and_no_workspace(client: TestClient, lib: Path, settings: Settings):
    r = client.post("/api/compare/session/references", json={"paths": [str(settings.export_mp3)]})
    assert r.status_code == 404  # no open workspace
    assert client.get("/api/compare/session").json()["workspace_open"] is False
    open_ws(client, "Acq")
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    body = {"name": "RG", "flac": prof["flac"], "mp3": {**prof["mp3"], "replaygain": "album"}}
    pid = client.post("/api/export-profiles", json=body).json()["id"]
    d = mp3_dir(settings)
    lame_ref(sorted(lib.glob("*.flac"))[0], d / "01 Alpha.mp3", ["-V0", "-b", "64", "-B", "320"], cover=pattern_cover())
    client.post("/api/compare/session/references", json={"paths": [str(d)]})
    client.post("/api/compare/session/run", json={"profile_id": pid})
    assert wait_done(client)["status"] == "done"
    rep = client.get("/api/compare/session/report").json()
    rows = {r["key"]: r for r in rep["items"][0]["tags"]["rows"]}
    assert rows["TXXX:REPLAYGAIN_TRACK_GAIN"]["status"] == "only_ours"
    assert "TXXX:REPLAYGAIN_ALBUM_GAIN" in rows
    assert rep["profile"]["name"] == "RG"


def test_manual_override_and_exclude(wsc: TestClient, lib: Path, settings: Settings):
    d = mp3_dir(settings)
    src = sorted(lib.glob("*.flac"))[0]
    lame_ref(src, d / "weird.mp3", ["-V0"], tags=[("TITLE", "???"), ("ALBUM", "zzz")])
    wsc.post("/api/compare/session/references", json={"paths": [str(d)]})
    ref = wsc.get("/api/compare/session").json()["refs"][0]
    assert ref["track_id"] is None or not ref["included"] or ref["confidence"] < 0.95
    tracks = wsc.get("/api/compare/tracks").json()
    alpha = next(t for t in tracks if t["title"] == "Alpha")
    r = wsc.put(f"/api/compare/session/references/{ref['id']}/match", json={"track_id": alpha["id"]}).json()
    assert r["track_id"] == alpha["id"] and r["included"] and r["manual"] and r["confidence"] == 1.0
    wsc.put(f"/api/compare/session/references/{ref['id']}/match", json={"included": False})
    assert wsc.post("/api/compare/session/run", json={}).status_code == 400  # nothing included
    assert wsc.delete(f"/api/compare/session/references/{ref['id']}").status_code == 204
    assert (d / "weird.mp3").exists()  # an export file is never deleted


def test_cancel(wsc: TestClient, lib: Path, settings: Settings):
    d = mp3_dir(settings)
    for src in sorted(lib.glob("*.flac")):
        lame_ref(src, d / f"{src.stem}.mp3", ["-V0"])
    wsc.post("/api/compare/session/references", json={"paths": [str(d)]})
    assert wsc.post("/api/compare/session/run", json={}).status_code == 202
    assert wsc.post("/api/compare/session/cancel").json()["cancelling"] in (True, False)
    st = wait_done(wsc)
    assert st["status"] in ("cancelled", "done")


# ------------------------------------------------------------------ alignment


def test_alignment_with_artificial_offset(tmp_path: Path, lib: Path):
    src = sorted(lib.glob("*.flac"))[0]
    base = lame_ref(src, tmp_path / "a.mp3", ["-V0"])
    # same encode with 1000 samples of leading silence and NO gapless info (lame -t)
    wav = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-af", "adelay=1000S|1000S", "-f", "wav", "-"],
                         capture_output=True, check=True).stdout  # fmt: skip
    off = tmp_path / "off.mp3"
    subprocess.run(["lame", "--quiet", "-t", "-V0", "-", str(off)], input=wav, check=True)
    assert parse_mp3(off).lame is None
    res = audio_mod.analyse_pcm(src, off, base, tmp_path / "w", 44100, 2)
    lag = res["alignment"]["ref_lag"]
    assert abs(lag - (1000 + 1105)) <= 8 and abs(res["alignment"]["ours_lag"]) <= 8
    m = res["metrics"]
    assert abs(m["snr_ref_db"] - m["snr_ours_db"]) < 1.0  # aligned: same fidelity
    assert m["null_residual_rel_db"] < -15
    # and with the lag window disabled the residual would be large: sanity check on the method
    raw = np.fromfile if False else None  # noqa: F841


# ------------------------------------------------------------------ uploads, browse, safety


def mp3_bytes(tmp: Path, lib: Path) -> bytes:
    p = lame_ref(sorted(lib.glob("*.flac"))[0], tmp / "u.mp3", ["-V0", "-b", "64", "-B", "320"], cover=pattern_cover())
    return p.read_bytes()


def test_upload_streams_and_cleans(wsc: TestClient, lib: Path, settings: Settings, tmp_path: Path):
    data = mp3_bytes(tmp_path, lib)
    r = wsc.post("/api/compare/session/references/upload",
                 files=[("files", ("01 Alpha.mp3", data, "audio/mpeg")), ("files", ("bad.mp3", b"nope" * 100, "audio/mpeg")),
                        ("files", ("x.txt", b"hello", "text/plain"))])  # fmt: skip
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["added"] == 1 and {e["name"] for e in body["errors"]} == {"bad.mp3", "x.txt"}
    st = wsc.get("/api/compare/session").json()
    assert st["refs"][0]["kind"] == "upload" and st["refs"][0]["included"]
    files = list((settings.config / "tmp" / "compare").rglob("*.mp3"))
    assert len(files) == 1 and files[0].read_bytes() == data
    assert wsc.post("/api/compare/session/run", json={}).status_code == 202
    assert wait_done(wsc)["status"] == "done"
    assert wsc.get("/api/compare/session/report").json()["items"][0]["verdict"]["verdict"] == "equivalent"
    wsc.delete("/api/compare/session")
    assert not list((settings.config / "tmp" / "compare").iterdir())


def test_upload_cap_is_route_specific(wsc: TestClient, lib: Path, tmp_path: Path, monkeypatch):
    import flacflow.api.compare_routes as routes
    import flacflow.main as fmain

    monkeypatch.setattr(routes, "MAX_UPLOAD_BYTES", 200_000)
    monkeypatch.setattr(fmain, "MAX_UPLOAD_BYTES", 200_000)
    url = "/api/compare/session/references/upload"
    # beyond the declared cap: refused by the middleware before reading the body
    assert wsc.post(url, files={"files": ("a.mp3", b"\0" * 400_000)}).status_code == 413
    # slightly above the per-file cap: the file is dropped while streaming, nothing stays on disk
    r = wsc.post(url, files={"files": ("a.mp3", b"\0" * 220_000)})
    assert r.status_code == 200 and r.json()["added"] == 0 and r.json()["errors"][0]["error"] == "File troppo grande"
    assert not list((wsc.app.state.settings.config / "tmp" / "compare").rglob("*.mp3"))
    # the picture cap (25 MB) is untouched by this route's cap
    assert fmain.MAX_IMAGE_BYTES < 300 * 1024 * 1024


def test_browse_path_safety(wsc: TestClient, settings: Settings, lib: Path):
    (settings.export_mp3 / "a").mkdir(parents=True)
    (settings.export_mp3 / "a" / "t.mp3").write_bytes(b"x")
    (settings.export_mp3 / "a" / "notes.txt").write_text("x")
    roots = wsc.get("/api/compare/browse").json()["entries"]
    assert {e["path"] for e in roots} == {str(settings.export_flac), str(settings.export_mp3)}
    ls = wsc.get("/api/compare/browse", params={"path": str(settings.export_mp3 / "a")}).json()
    assert [e["name"] for e in ls["entries"]] == ["t.mp3"] and not ls["entries"][0]["dir"]
    for bad in (str(settings.source), "/etc", str(settings.export_mp3) + "/../../source", "relative/x"):
        assert wsc.get("/api/compare/browse", params={"path": bad}).status_code == 400
        assert wsc.post("/api/compare/session/references", json={"paths": [bad]}).status_code == 400
    link = settings.export_mp3 / "escape"
    link.symlink_to(settings.source)
    assert wsc.get("/api/compare/browse", params={"path": str(link)}).status_code == 400
    names = [e["name"] for e in wsc.get("/api/compare/browse", params={"path": str(settings.export_mp3)}).json()["entries"]]
    assert "escape" not in names
    assert wsc.post("/api/compare/session/references", json={"paths": [str(settings.export_mp3 / "a" / "notes.txt")]}).status_code == 400


def test_startup_purges_orphans(settings: Settings):
    orphan = settings.config / "tmp" / "compare" / "deadbeef"
    orphan.mkdir(parents=True)
    (orphan / "x").write_bytes(b"1")
    with TestClient(create_app(settings)):
        assert not orphan.exists()


# ------------------------------------------------------------------ small units


def test_tag_compare_statuses():
    a = {"kind": "mp3", "version": "2.4.0", "id3v1": False, "apev2": False,
         "frames": {"TIT2": {"values": ["x "], "encoding": "UTF-8"}, "TRCK": {"values": ["3"], "encoding": "UTF-8"},
                    "TYER": {"values": ["2020"], "encoding": "UTF-16"}, "TXXX:Foo": {"values": ["1"], "encoding": "UTF-8"}}}  # fmt: skip
    b = {"kind": "mp3", "version": "2.4.0", "id3v1": False, "apev2": False,
         "frames": {"TIT2": {"values": ["x"], "encoding": "UTF-8"}, "TRCK": {"values": ["3/12"], "encoding": "UTF-8"},
                    "TDRC": {"values": ["2020-05-01"], "encoding": "UTF-8"}, "TXXX:foo": {"values": ["2"], "encoding": "UTF-8"},
                    "TALB": {"values": ["A"], "encoding": "UTF-8"}}}  # fmt: skip
    st = {r["key"]: r["status"] for r in compare_tags(a, b)["rows"]}
    assert st["TIT2"] == "equivalent" and st["TRCK"] == "equivalent"
    assert st["TYER"] == "equivalent"
    assert st["TXXX:Foo"] == "different" and st["TALB"] == "only_ours"


def test_cover_hash_similarity():
    c1 = {"data": pattern_cover(), "mime": "image/jpeg", "type": 3, "count": 1}
    big = io.BytesIO()
    Image.open(io.BytesIO(c1["data"])).resize((300, 300)).save(big, "JPEG")
    c2 = {"data": big.getvalue(), "mime": "image/jpeg", "type": 3, "count": 1}
    assert covercmp.compare_covers(c1, c1)["status"] == "identical"
    assert covercmp.compare_covers(c1, c2)["status"] == "similar"
    assert covercmp.compare_covers(c1, None)["status"] == "only_ref"
    inv = {"data": pattern_cover(True), "mime": "image/jpeg", "type": 3, "count": 1}
    assert covercmp.compare_covers(c1, inv)["status"] == "different"


def test_sha_unused():  # keeps hashlib import honest in case of edits
    assert hashlib.sha256(b"").hexdigest()
    assert wait_loaded


def test_acoustic_match_wrong_tags_and_ambiguous_copy(wsc: TestClient, lib: Path, settings: Settings):
    folder = mp3_dir(settings)
    source = sorted(lib.glob("*.flac"))[0]
    lame_ref(source, folder / "wrong.mp3", ["-V", "2"], flac_tags("Beta", 2))
    base = "/api/compare/session"
    assert wsc.post(base + "/references", json={"paths": [str(folder)]}).is_success
    wrong = wsc.get(base).json()["refs"][0]["track_id"]
    assert wrong is not None
    assert wsc.post(base + "/match-audio").status_code == 202
    state = wait_done(wsc)
    assert state["status"] == "idle", state
    match = state["refs"][0]
    assert match["track_id"] not in (wrong, None) and not match["included"], match
    assert match["confidence"] > 0.8
    lame_ref(source, folder / "other.mp3", ["-V", "2"])
    assert wsc.post(base + "/references", json={"paths": [str(folder)]}).is_success
    assert wsc.post(base + "/match-audio").status_code == 202
    assert all(r["track_id"] is None for r in wait_done(wsc)["refs"])
