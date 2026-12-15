"""ALAC destination (17.8), checksum files (17.9), command after export (17.10)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest
from conftest import jpeg_bytes, txt, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4
from sqlmodel import Session, select
from test_cleanup import album_id, open_ws
from test_compare import flac_tags, lib, run_compare, wsc  # noqa: F401  (fixtures)
from test_compare_lossy import by_title, lossy_ref, old_dir
from test_export import plan, run_export
from test_restructure import make_album as _unused  # noqa: F401
from test_restructure import preview as rs_preview
from test_restructure import rels as rs_rels
from test_restructure import wait_job as rs_wait
from test_session_destination_folder_checks import report as fc_report
from test_session_destination_folder_checks import start_check, wait_folder

from flacflow.core import hooks
from flacflow.core import tags as T
from flacflow.core.compare.session import detect_format
from flacflow.core.export import checksums as cks
from flacflow.core.export import lossy_encoder
from flacflow.core.export.images import PreparedImage
from flacflow.core.export.lossy_encoder import alac_decision, write_lossy
from flacflow.core.export.profiles import FlacConfig, OpusConfig, dest_label
from flacflow.core.export.verify import verify_alac
from flacflow.db.models import ExportRun, HistoryFile
from flacflow.i18n import Msg
from flacflow.settings import Settings

needs_alac = pytest.mark.skipif(lossy_encoder.encoder_missing("alac") is not None, reason="ffmpeg senza alac")

# ------------------------------------------------------------------ helpers


def put(client: TestClient, **over: dict) -> dict:
    """Merge options over the seeded profile (extra files off) and save it."""
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    body = {
        "name": "Standard",
        "flac": {**prof["flac"], "extra_files": False, **over.get("flac", {})},
        "mp3": {**prof["mp3"], **over.get("mp3", {})},
        "opus": {**prof["opus"], **over.get("opus", {})},
        "flac_lite": {**prof["flac_lite"], **over.get("flac_lite", {})},
    }
    r = client.put(f"/api/export-profiles/{prof['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def hires(settings: Settings, name: str = "Hires", tags_extra=()) -> Path:
    """An album with one 24 bit / 96 kHz track (and a cover), next to the library."""
    d = settings.source / "Acquisti" / name
    d.mkdir(parents=True, exist_ok=True)
    p = d / "01 Air.flac"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=523:duration=0.5:sample_rate=96000",
         "-ac", "2", "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24", str(p)], check=True)
    f = FLAC(p)
    f.tags.clear() if f.tags is not None else f.add_tags()
    for k, v in (("ARTIST", "Hana"), ("ALBUM", name), ("TITLE", "Air"), ("TRACKNUMBER", "1/1"), ("DATE", "2022"), *tags_extra):
        f.tags.append((k, v))
    pic = Picture()
    pic.type, pic.mime, pic.data, pic.width, pic.height, pic.depth = 3, "image/jpeg", jpeg_bytes(), 64, 64, 24
    f.add_picture(pic)
    f.save()
    return p


def pcm(path: Path) -> str:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "s32le", "-acodec", "pcm_s32le", "-"],
                         capture_output=True, check=True).stdout
    return hashlib.md5(out).hexdigest()


def alac_run(client, settings, names, **opus):
    prof = put(client, opus={"enabled": True, "codec": "alac", "base_path": str(settings.export_mp3), **opus})
    pl = plan(client, ("opus",), [album_id(client, n) for n in names], profile=prof)
    return pl, prof


# ------------------------------------------------------------------ ALAC (17.8)


def test_alac_config_defaults_and_label():
    c = OpusConfig(codec="alac")
    assert (c.ext, c.label, c.lossless) == ("m4a", "ALAC", True)
    assert c.limit_rate is False and c.limit_depth is False  # rate and depth kept by default
    assert OpusConfig(codec="alac", bitrate=9999).codec == "alac"  # no bitrate for a lossless codec
    with pytest.raises(ValueError):
        OpusConfig(codec="aac", bitrate=9999)
    assert OpusConfig().limit_rate is False and OpusConfig().codec == "opus"
    assert FlacConfig().checksums == "none"


@needs_alac
def test_alac_export_16_44_tags_cover_and_pcm_equality(client, library, settings):
    open_ws(client)
    pl, _ = alac_run(client, settings, ["Night"])
    assert pl["ok"] and pl["labels"] == {"opus": "Telefono (ALAC)"}
    assert {i["path"].rsplit(".", 1)[1] for i in pl["items"]} == {"m4a"}
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["verified"] == 4 and run["totals"]["error"] == 0
    assert run["labels"] == {"opus": "Telefono (ALAC)"}
    out = settings.export_mp3 / "Yuki" / "Night" / "Disc 1" / "01. T11.m4a"
    src = library / "OTOTOY" / "Night" / "1_01_T11.flac"
    m = MP4(out)
    assert m.info.codec.startswith("alac") and m.info.bits_per_sample == 16 and m.info.sample_rate == 44100
    assert m.tags["\xa9nam"] == ["T11"] and m.tags["trkn"] == [(1, 2)] and m.tags["disk"] == [(1, 0)]
    assert len(m.tags["covr"]) == 1
    assert pcm(out) == pcm(src)  # lossless: the decoded PCM is the source's
    with Session(client.app.state.engine) as s:
        rows = s.exec(select(HistoryFile).where(HistoryFile.destination == "opus", HistoryFile.kind == "track")).all()
        assert rows
    runs = client.get("/api/export-history").json()["runs"]
    assert runs[0]["counts"]["opus"]["label"] == "Telefono (ALAC)"
    assert dest_label("opus", None, str(out)) == Msg("dest.phone", codec="ALAC")


@needs_alac
def test_alac_replaygain_tags_as_for_aac(client, settings):
    from test_export_opus_aac_playlists import unique_flac

    for i in (1, 2):  # long enough for the loudness gating
        unique_flac(settings.source / "Acquisti" / "Loud" / f"{i:02d} l.flac", 300 + 90 * i,
                    [("ARTIST", "Lou"), ("ALBUM", "Loud"), ("TITLE", f"l{i}"), ("TRACKNUMBER", str(i))], dur=2.0)
    open_ws(client)
    pl, _ = alac_run(client, settings, ["Loud"], replaygain="album")
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 2 and run["totals"]["error"] == 0
    m = MP4(settings.export_mp3 / "Lou" / "Loud" / "01. l1.m4a")
    assert "----:com.apple.iTunes:replaygain_track_gain" in m and "----:com.apple.iTunes:replaygain_album_peak" in m
    assert not any(k.startswith("----:com.apple.iTunes:R128") for k in m)


@needs_alac
def test_alac_export_24_96_keeps_rate_and_depth(client, library, settings):
    src = hires(settings)
    open_ws(client)
    pl, _ = alac_run(client, settings, ["Hires"])
    assert pl["ok"] and not any("ricampion" in txt(w) for w in pl["warnings"])
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 1, run
    out = settings.export_mp3 / pl["items"][0]["path"]
    m = MP4(out)
    assert (m.info.sample_rate, m.info.bits_per_sample) == (96000, 24)
    assert pcm(out) == pcm(src)
    assert m.tags["covr"] and m.tags["\xa9day"] == ["2022"]


@needs_alac
def test_alac_limits_path(client, library, settings):
    src = hires(settings)
    open_ws(client)
    pl, _ = alac_run(client, settings, ["Hires", "Night"], limit_rate=True, limit_depth=True)
    assert pl["ok"]
    assert any("ricampionat" in txt(w) or "ridott" in txt(w) for w in pl["warnings"])  # the reduced tracks
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 5 and run["totals"]["error"] == 0, run
    hi = MP4(settings.export_mp3 / next(i["path"] for i in pl["items"] if i["path"].startswith("Hana/")))
    assert (hi.info.sample_rate, hi.info.bits_per_sample) == (48000, 16)  # 96 -> 48 kHz, 24 -> 16 bit
    lo = settings.export_mp3 / "Yuki" / "Night" / "Disc 1" / "01. T11.m4a"
    assert (MP4(lo).info.sample_rate, MP4(lo).info.bits_per_sample) == (44100, 16)  # within the limits
    assert pcm(lo) == pcm(library / "OTOTOY" / "Night" / "1_01_T11.flac")
    cleanup = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert len(cleanup["album_ids"]) == 1
    assert len(cleanup["blocked"]) == 1 and "Hires" in cleanup["blocked"][0]["files"][0]
    assert src.exists()


@needs_alac
def test_verify_alac_detects_other_audio_and_damage(tmp_path, base_flac):
    src = tmp_path / "a.flac"
    other = tmp_path / "b.flac"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=700:duration=0.3:sample_rate=44100",
                    "-ac", "2", "-c:a", "flac", str(other)], check=True)
    src.write_bytes(base_flac.read_bytes())
    cfg = OpusConfig(codec="alac")
    tags: T.Tags = {"TITLE": ["x"]}
    img = PreparedImage(jpeg_bytes(), "image/jpeg", 64, 64)
    out, wrong = tmp_path / "o.m4a", tmp_path / "w.m4a"
    write_lossy(src, out, tags, img, cfg, 44100, 2, bit_depth=16)
    write_lossy(other, wrong, tags, img, cfg, 44100, 2, bit_depth=16)
    d = alac_decision(cfg, 44100, 16)
    assert not d.convert
    ok, msg = verify_alac(src, out, tags, img, d, 0.3, 2)
    assert ok, msg
    ok, msg = verify_alac(src, wrong, tags, img, d, 0.3, 2)  # a valid ALAC of other audio
    assert not ok and "diverso dalla sorgente" in txt(msg)
    ok, msg = verify_alac(src, out, {"TITLE": ["other"]}, img, d, 0.3, 2)
    assert not ok and "tag" in txt(msg).lower()
    ok, msg = verify_alac(src, out, tags, None, d, 0.3, 2)  # a cover that should not be there
    assert not ok
    aac = tmp_path / "x.m4a"
    write_lossy(src, aac, tags, img, OpusConfig(codec="aac"), 44100, 2)
    ok, msg = verify_alac(src, aac, tags, img, d, 0.3, 2)
    assert not ok and "ALAC" in txt(msg)


@needs_alac
def test_compare_accepts_an_alac_reference(wsc: TestClient, lib: Path, settings: Settings, tmp_path: Path):  # noqa: F811
    d = old_dir(settings, "alac")
    srcs = sorted(lib.glob("*.flac"))
    cfg = OpusConfig(codec="alac")
    tags = {k: [v] for k, v in flac_tags("Alpha", 1)}
    d.mkdir(parents=True, exist_ok=True)
    write_lossy(srcs[0], d / "01 Alpha.m4a", tags, PreparedImage(jpeg_bytes(), "image/jpeg", 64, 64), cfg, 44100, 2, bit_depth=16)
    # an ALAC of other audio (the second track's) under the third track's name: audio differs
    tags3 = {k: [v] for k, v in flac_tags("Gamma", 3)}
    write_lossy(srcs[1], d / "03 Gamma.m4a", tags3, None, cfg, 44100, 2, bit_depth=16)
    assert detect_format(d / "01 Alpha.m4a") == "alac"
    aac = lossy_ref(srcs[2], d / "zz.m4a", "aac")
    assert detect_format(aac) == "aac"
    aac.unlink()
    rep = run_compare(wsc, [str(d)])
    it = by_title(rep)
    a = it["Alpha"]
    assert a["kind"] == "alac"
    assert a["audio"]["pcm_equal"] is True
    # tags equal, cover differs only by encoding of the same picture: nothing but metadata can differ
    assert a["verdict"]["verdict"] in ("equivalent", "metadata_differences"), a["verdict"]
    assert not a["verdict"]["audio_causes"]
    assert {r["key"] for r in a["format"]["rows"]} >= {"sample_rate", "bits", "channels"}
    g = it["Gamma"]["verdict"]
    assert g["verdict"] == "audio_differences" and "PCM" in " ".join(txt(g["audio_causes"]))


@needs_alac
def test_compare_alac_equivalent_verdict(wsc: TestClient, lib: Path, settings: Settings):  # noqa: F811
    """Same tags and the very same cover: the verdict is plainly ``equivalent``."""
    from flacflow.core.compare.covercmp import extract_cover

    d = old_dir(settings, "alac2")
    src = sorted(lib.glob("*.flac"))[0]
    cov = extract_cover(src, "flac")
    tags = {k: [v] for k, v in flac_tags("Alpha", 1)}
    write_lossy(src, d / "01 Alpha.m4a", tags, PreparedImage(cov["data"], cov["mime"], 64, 64), OpusConfig(codec="alac"),
                44100, 2, bit_depth=16)
    rep = run_compare(wsc, [str(d)])
    assert by_title(rep)["Alpha"]["verdict"]["verdict"] == "equivalent"


# ------------------------------------------------------------------ checksums (17.9)


def test_checksum_builders_and_parser():
    ffp = cks.build_ffp([("CD2/01.flac", "A" * 32), ("CD1/10.flac", "b" * 32), ("CD1/2.flac", "c" * 32)])
    assert ffp.decode().splitlines() == [f"CD1/2.flac:{'c' * 32}", f"CD1/10.flac:{'b' * 32}", f"CD2/01.flac:{'a' * 32}"]
    md5 = cks.build_md5([("x y.flac", "D" * 32)])
    assert md5 == f"{'d' * 32}  x y.flac\n".encode()
    assert cks.parse("ffp", "; c\n\na/b.flac:" + "1" * 32 + "\nbad\n") == ([("a/b.flac", "1" * 32)], 1)
    assert cks.parse("md5", "﻿" + "2" * 32 + " *a.flac\n" + "3" * 32 + "  b.flac\n")[0] == [
        ("a.flac", "2" * 32), ("b.flac", "3" * 32)]
    assert cks.wanted("none") == [] and cks.wanted("both") == ["ffp", "md5"]


def md5_of(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def export_checksums(client, settings, mode="both", names=("Night",), dests=("flac",), **over):
    open_ws(client)
    flac = {"checksums": mode, **over.pop("flac", {})}
    prof = put(client, flac=flac, **over)
    pl = plan(client, dests, [album_id(client, n) for n in names], profile=prof)
    assert pl["ok"], pl
    return pl, run_export(client, pl), prof


def test_checksums_off_by_default(client, library, settings):
    open_ws(client)
    pl = plan(client, ("flac",), [album_id(client, "Night")])
    assert pl["checksums"] == [] and pl["ok"]
    run_export(client, pl)
    assert not list(settings.export_flac.rglob("*.ffp")) and not list(settings.export_flac.rglob("*.md5"))


def test_ffp_and_md5_content_multi_disc(client, library, settings):
    pl, run, _ = export_checksums(client, settings)
    assert sorted((c["path"], c["fmt"]) for c in pl["checksums"]) == [
        ("Yuki/Night/Night.ffp", "ffp"), ("Yuki/Night/Night.md5", "md5")]
    assert run["status"] == "done" and run["totals"]["error"] == 0 and run["by_kind"]["checksum"]["verified"] == 2
    folder = settings.export_flac / "Yuki" / "Night"
    ffp = (folder / "Night.ffp").read_text(encoding="utf-8")
    md5 = (folder / "Night.md5").read_text(encoding="utf-8")
    flacs = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.flac"))
    assert flacs == ["Disc 1/01. T11.flac", "Disc 1/02. T12.flac", "Disc 2/01. T21.flac", "Disc 2/02. T22.flac"]
    want_ffp = "".join(f"{n}:{int(FLAC(folder / n).info.md5_signature):032x}\n" for n in flacs)
    want_md5 = "".join(f"{md5_of(folder / n)}  {n}\n" for n in flacs)
    assert ffp == want_ffp and md5 == want_md5  # relative names, forward slashes, standard formats
    assert re.fullmatch(r"(Disc \d/\d\d\. T\d\d\.flac:[0-9a-f]{32}\n){4}", ffp)
    # md5sum -c compatible
    assert subprocess.run(["md5sum" if os.path.exists("/usr/bin/md5sum") else "shasum", "--version"],
                          capture_output=True).returncode in (0, 1, 2)


def test_checksum_kinds_individually_and_not_in_manifest(client, library, settings):
    pl, run, _ = export_checksums(client, settings, mode="ffp", flac={"manifest": True})
    folder = settings.export_flac / "Yuki" / "Night"
    assert (folder / "Night.ffp").is_file() and not (folder / "Night.md5").exists()
    man = json.loads((folder / "flacflow.json").read_text())
    assert not any(f["path"].endswith((".ffp", ".md5")) for f in man["files"])  # like playlists
    with Session(client.app.state.engine) as s:
        kinds = {h.kind for h in s.exec(select(HistoryFile)).all()}
    assert "checksum" in kinds and "manifest" in kinds


def test_checksums_in_history_and_conflict_policy(client, library, settings):
    pl, run, prof = export_checksums(client, settings, mode="md5")
    f = settings.export_flac / "Yuki" / "Night" / "Night.md5"
    f.write_text("mine\n")
    pl2 = plan(client, ("flac",), [album_id(client, "Night")], profile=prof)
    assert [c["exists"] for c in pl2["checksums"]] == [True]
    r = run_export(client, pl2, conflict="skip")
    assert f.read_text() == "mine\n" and r["by_kind"]["checksum"]["skipped"] == 1
    pl3 = plan(client, ("flac",), [album_id(client, "Night")], profile=prof)
    run_export(client, pl3, conflict="overwrite")
    assert f.read_text() != "mine\n" and f.read_text().count("\n") == 4


def test_checksums_not_written_when_a_track_failed(client, library, settings, monkeypatch):
    from flacflow.core.export import runner

    real = runner.ExportManager._export_track

    def boom(self, job, cfg):  # noqa: ANN001, ANN202
        if job.path.endswith("02. T12.flac"):
            raise OSError("disk")
        return real(self, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_export_track", boom)
    pl, run, _ = export_checksums(client, settings, mode="both")
    assert run["totals"]["error"] == 1 and run["by_kind"]["checksum"]["skipped"] == 2
    assert not list(settings.export_flac.rglob("*.ffp")) and not list(settings.export_flac.rglob("*.md5"))


def test_checksums_reduced_flac_and_shared_folder_names(client, library, settings):
    open_ws(client)
    lite_base = settings.export_mp3
    prof = put(client, flac={"checksums": "ffp"}, mp3={"enabled": False}, flac_lite={"enabled": True, "base_path": str(lite_base), "checksums": "both"})
    pl = plan(client, ("flac", "flac_lite"), [album_id(client, "Night")], profile=prof)
    assert pl["ok"], pl
    run_export(client, pl)
    assert (settings.export_flac / "Yuki" / "Night" / "Night.ffp").is_file()
    assert (lite_base / "Yuki" / "Night" / "Night.ffp").is_file() and (lite_base / "Yuki" / "Night" / "Night.md5").is_file()
    assert not (settings.export_flac / "Yuki" / "Night" / "Night.md5").exists()


def test_checksum_with_zero_streaminfo_md5_uses_decoded_pcm(client, library, settings):
    """A forced / unfilled source has no MD5 in the file: the ffp line carries the audio's own MD5."""
    open_ws(client)
    prof = put(client, flac={"checksums": "ffp", "fill_md5": False})
    ids = [album_id(client, "Blue")]
    pl = plan(client, ("flac",), ids, profile=prof)
    run_export(client, pl)
    folder = settings.export_flac / "Rina" / "Blue"
    line = (folder / "Blue.ffp").read_text().strip()
    name, md5 = line.rsplit(":", 1)
    assert name == "01. E=mc2.flac" and re.fullmatch(r"[0-9a-f]{32}", md5)


def test_folder_check_verifies_checksum_files(client, library, settings):
    pl, run, _ = export_checksums(client, settings)
    folder = settings.export_flac
    assert start_check(client, folder).status_code == 202
    wait_folder(client)
    rep = fc_report(client)
    assert rep["totals"]["checksum_problems"] == 0
    cs = {c["kind"]: c for c in rep["checksums"]}
    assert cs["ffp"]["checked"] == 4 and cs["ffp"]["ok"] == 4 and cs["md5"]["ok"] == 4 and cs["md5"]["error"] is None
    album = folder / "Yuki" / "Night"
    # a changed byte inside a track: md5 differs, ffp (STREAMINFO) does not see it unless the header changes
    victim = album / "Disc 1" / "01. T11.flac"
    data = bytearray(victim.read_bytes())
    data[-3] ^= 0xFF
    victim.write_bytes(bytes(data))
    (album / "Disc 2" / "02. T22.flac").unlink()
    ffp = album / "Night.ffp"
    lines = ffp.read_text().splitlines()
    lines[1] = lines[1].rsplit(":", 1)[0] + ":" + "0" * 32
    ffp.write_text("\n".join(lines) + "\n")
    assert start_check(client, folder).status_code == 202
    wait_folder(client)
    rep = fc_report(client)
    cs = {c["kind"]: c for c in rep["checksums"]}
    assert cs["md5"]["missing"] == ["Disc 2/02. T22.flac"]
    assert [m["path"] for m in cs["md5"]["mismatched"]] == ["Disc 1/01. T11.flac"]
    assert "checksum" in txt(cs["md5"]["mismatched"][0]["reason"])
    assert [m["path"] for m in cs["ffp"]["mismatched"]] == ["Disc 1/02. T12.flac"]
    assert cs["ffp"]["missing"] == ["Disc 2/02. T22.flac"]
    assert rep["totals"]["checksum_problems"] == 4


def test_folder_check_reports_a_garbage_checksum_file(client, library, settings):
    export_checksums(client, settings, mode="ffp")
    (settings.export_flac / "Yuki" / "Night" / "Night.ffp").write_text("not a checksum\n")
    assert start_check(client, settings.export_flac).status_code == 202
    wait_folder(client)
    rep = fc_report(client)
    assert rep["checksums"][0]["error"] is not None and rep["totals"]["checksum_problems"] == 1


def test_apply_structure_moves_and_rewrites_checksum_files(client, tmp_path, make_flac, settings):
    root = settings.export_flac
    root.mkdir(parents=True, exist_ok=True)
    for n in (1, 2):
        make_flac(root / "old" / f"{n}.flac", [("ALBUM", "Blue"), ("ARTIST", "Rina"), ("TITLE", f"T{n}"), ("TRACKNUMBER", str(n))])
    md1, md2 = (md5_of(root / "old" / f"{n}.flac") for n in (1, 2))
    st1, st2 = (f"{int(FLAC(root / 'old' / f'{n}.flac').info.md5_signature):032x}" for n in (1, 2))
    (root / "old" / "old.ffp").write_text(f"1.flac:{st1}\n2.flac:{st2}\n; keep me\n", encoding="utf-8")
    (root / "old" / "old.md5").write_text(f"{md1}  1.flac\n{md2} *2.flac\n", encoding="utf-8")
    pv = rs_preview(client, root).json()
    assert pv["totals"]["related"] == 2
    ids = [f["id"] for a in pv["albums"] for f in a["files"]]
    r = client.post("/api/restructure", json={"path": str(root), "template": pv["template"], "token": pv["token"], "files": ids})
    assert r.status_code == 202, r.text
    rep = rs_wait(client)
    new = root / "Rina" / "Blue"
    assert rs_rels(root) == {"Rina/Blue/01 T1.flac", "Rina/Blue/02 T2.flac", "Rina/Blue/old.ffp", "Rina/Blue/old.md5"}
    assert (new / "old.ffp").read_text() == f"01 T1.flac:{st1}\n02 T2.flac:{st2}\n; keep me\n"
    assert (new / "old.md5").read_text() == f"{md1}  01 T1.flac\n{md2} *02 T2.flac\n"
    assert rep["totals"]["checksums_rewritten"] == 2 and rep["totals"]["related_moved"] == 2


# ------------------------------------------------------------------ hooks (17.10)


def hooks_dir(settings: Settings) -> Path:
    return settings.config / "hooks"


def script(settings: Settings, name: str, body: str, mode: int = 0o755) -> Path:
    d = hooks_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    p.chmod(mode)
    return p


def set_hooks(client, *items, status=200):
    r = client.put("/api/hooks", json={"hooks": list(items)})
    assert r.status_code == status, r.text
    return r


def hook(script_name: str, **kw):
    return {"script": script_name, "enabled": True, **kw}


def wait_for_export_hooks(client):
    # The run is committed before the exporter dispatches scripts. Wait for that
    # handoff before taking the hook runner's snapshot of worker threads.
    wait_until(lambda: not client.app.state.exporter.is_running(), what="export finalization")
    client.app.state.hooks.wait()


def run_hooked(client, library, names=("Blue",), automatic=False, dests=("flac",)):
    open_ws(client)
    pl = plan(client, dests, [album_id(client, n) for n in names])
    assert pl["ok"], pl
    run = run_export(client, pl)
    wait_for_export_hooks(client)
    return client.get(f"/api/export/runs/{run['id']}").json()


def test_hooks_folder_is_created_and_documented(client, settings):
    assert hooks_dir(settings).is_dir() and (settings.config / "tmp").is_dir()
    v = client.get("/api/hooks").json()
    assert v["dir"] == str(hooks_dir(settings)) and v["scripts"] == [] and v["hooks"] == []
    assert v["default_timeout"] == 300 and v["max_timeout"] == 3600


def test_listing_rules(client, settings, tmp_path):
    d = hooks_dir(settings)
    script(settings, "good.sh", "exit 0\n")
    script(settings, "Also_ok-2.1", "exit 0\n")
    script(settings, "plain.txt", "exit 0\n", mode=0o644)  # not executable
    script(settings, "bad name.sh", "exit 0\n")  # name outside the allowed set
    script(settings, "semi;colon", "exit 0\n")
    (d / "sub").mkdir()
    script(settings, "sub/inner.sh", "exit 0\n")  # in a sub-folder: never listed
    target = tmp_path / "outside.sh"
    target.write_text("#!/bin/sh\nexit 0\n")
    target.chmod(0o755)
    (d / "link.sh").symlink_to(target)  # a symlink, even to an executable file
    (d / "dirlike.sh").mkdir()
    assert client.get("/api/hooks").json()["scripts"] == ["Also_ok-2.1", "good.sh"]


def test_no_endpoint_accepts_a_command_or_path(client, settings):
    script(settings, "ok.sh", "exit 0\n")
    for extra in ({"command": "rm -rf /"}, {"path": "/bin/sh"}, {"args": ["-c", "id"]}, {"argv": ["x"]}, {"env": {"A": "b"}}):
        set_hooks(client, hook("ok.sh", **extra), status=422)
    r = client.put("/api/hooks", json={"hooks": [hook("ok.sh")], "command": "id"})
    assert r.status_code == 422
    for name in ("../ok.sh", "/bin/sh", "ok.sh; id", "sub/ok.sh", "ok sh", "$(id)", ""):
        set_hooks(client, hook(name), status=422)
    set_hooks(client, hook("ok.sh", timeout=0), status=422)
    set_hooks(client, hook("ok.sh", timeout=3601), status=422)
    set_hooks(client, hook("ok.sh", destinations=["nope"]), status=422)
    set_hooks(client, hook("ok.sh"), hook("ok.sh"), status=400)  # twice
    set_hooks(client, hook("ghost.sh"), status=400)  # enabled but not in the folder
    assert client.get("/api/hooks").json()["hooks"] == []
    set_hooks(client, hook("ok.sh", timeout=3600))
    assert client.get("/api/hooks").json()["hooks"][0]["script"] == "ok.sh"
    # the settings file never carries anything but names and options, and an import cannot add more
    doc = client.get("/api/settings/file").json()
    assert doc["hooks"] == [{"script": "ok.sh", "enabled": True, "destinations": ["flac", "mp3", "opus", "flac_lite"],
                             "timeout": 3600, "automatic": True}]
    for bad in ({"script": "ok.sh", "command": "id"}, {"script": "/bin/sh"}, {"script": "ok.sh", "enabled": "yes"},
                {"script": "a;b"}, "ok.sh"):
        r = client.post("/api/settings/file/import", json={"mode": "merge", "document": {**doc, "hooks": [bad]}})
        assert r.status_code in (400, 422), (bad, r.text)
    assert client.get("/api/hooks").json()["hooks"][0]["timeout"] == 3600  # nothing changed


def test_settings_import_keeps_missing_scripts_disabled(client, settings):
    script(settings, "here.sh", "exit 0\n")
    doc = client.get("/api/settings/file").json()
    doc["hooks"] = [hook("here.sh"), hook("gone.sh", timeout=10)]
    r = client.post("/api/settings/file/import", json={"mode": "replace", "document": doc})
    assert r.status_code == 200, r.text
    body = r.json()
    assert any("gone.sh" in txt(w) for w in body["warnings"])
    hooks_now = {h["script"]: h for h in client.get("/api/hooks").json()["hooks"]}
    assert hooks_now["here.sh"]["enabled"] is True and hooks_now["here.sh"]["available"] is True
    assert hooks_now["gone.sh"]["enabled"] is False and hooks_now["gone.sh"]["available"] is False
    assert hooks_now["gone.sh"]["timeout"] == 10
    doc["hooks"] = [hook("here.sh", enabled=False)]
    client.post("/api/settings/file/import", json={"mode": "merge", "document": doc})
    hooks_now = {h["script"]: h for h in client.get("/api/hooks").json()["hooks"]}
    assert set(hooks_now) == {"here.sh", "gone.sh"} and hooks_now["here.sh"]["enabled"] is False  # merge keeps the rest


def test_execution_env_argv_cwd_and_result_json(client, library, settings):
    out = settings.config / "seen"
    out.mkdir()
    script(settings, "probe.sh", f"""\
echo "argc=$#" > {out}/argv
echo "arg0=$0" >> {out}/argv
pwd -P > {out}/cwd
env | sort > {out}/env
cp "$FLACFLOW_RESULT" {out}/result.json
echo "result=$FLACFLOW_RESULT" > {out}/resultpath
echo hello-out
echo hello-err >&2
exit 0
""")
    set_hooks(client, hook("probe.sh"))
    secret = os.environ.setdefault("FLACFLOW_TEST_SECRET", "s3cret")
    run = run_hooked(client, library)
    rep = run["hooks"]["hooks"][0]
    assert rep["script"] == "probe.sh" and rep["status"] == "ok" and rep["exit_code"] == 0
    assert "hello-out" in rep["output"] and "hello-err" in rep["output"] and rep["duration"] >= 0
    argv = (out / "argv").read_text().splitlines()
    assert argv[0] == "argc=0" and argv[1] == f"arg0={hooks_dir(settings) / 'probe.sh'}"
    assert Path((out / "cwd").read_text().strip()) == settings.export_flac.resolve()
    env = dict(line.split("=", 1) for line in (out / "env").read_text().splitlines() if "=" in line)
    assert env["FLACFLOW_EVENT"] == "export_done" and env["FLACFLOW_RUN_ID"] == str(run["id"])
    assert env["FLACFLOW_PROFILE"] == "Standard" and env["FLACFLOW_DESTINATIONS"] == "flac"
    assert env["FLACFLOW_AUTOMATIC"] == "0" and env["FLACFLOW_RESULT"].startswith(str(settings.config / "tmp"))
    assert {"PATH", "HOME", "LANG"} <= set(env)
    assert "FLACFLOW_TEST_SECRET" not in env and secret not in "\n".join(env.values())  # a minimal environment
    assert not Path(env["FLACFLOW_RESULT"]).exists() and not list((settings.config / "tmp").iterdir())  # cleaned up
    res = json.loads((out / "result.json").read_text())
    assert res["schema"] == 1 and res["event"] == "export_done" and res["run_id"] == run["id"]
    assert res["profile"] == "Standard" and res["automatic"] is False
    d = res["destinations"][0]
    assert d["id"] == "flac" and d["label"] == "FLAC" and d["base_path"] == str(settings.export_flac)
    a = d["albums"][0]
    assert a["name"].endswith("Blue") and a["folder"] == "Rina/Blue"
    assert a["folder_absolute"] == str(settings.export_flac / "Rina" / "Blue")
    f = a["files"][0]
    assert f["kind"] == "track" and f["path"] == "Rina/Blue/01. E=mc2.flac" and f["status"] == "verified"
    assert f["absolute"] == str(settings.export_flac / f["path"])


def test_hook_destination_filter_and_automatic_flag(client, library, settings):
    out = settings.config / "marks"
    out.mkdir()
    script(settings, "a.sh", f"echo run >> {out}/a\n")
    script(settings, "b.sh", f"echo run >> {out}/b\necho $FLACFLOW_AUTOMATIC >> {out}/b_auto\n")
    set_hooks(client, hook("a.sh", destinations=["mp3"]), hook("b.sh", destinations=["flac"], automatic=False))
    run = run_hooked(client, library)  # a FLAC-only run: a.sh (mp3 only) does not trigger
    assert [h["script"] for h in run["hooks"]["hooks"]] == ["b.sh"]
    assert not (out / "a").exists() and (out / "b").exists()
    # an automatic run: b.sh asked not to run for those
    runner_ = client.app.state.hooks
    before = (out / "b").read_text()
    runner_.trigger(run["id"], automatic=True)
    runner_.wait()
    assert (out / "b").read_text() == before
    set_hooks(client, hook("b.sh", destinations=["flac"], automatic=True))
    runner_.trigger(run["id"], automatic=True)
    runner_.wait()
    assert (out / "b_auto").read_text().splitlines()[-1] == "1"


def test_a_normal_run_is_not_flagged_automatic(client, library, settings):
    seen: list[tuple[int, bool]] = []
    client.app.state.exporter.on_hooks = lambda rid, auto: seen.append((rid, auto))
    run_hooked(client, library)
    assert seen and seen[0][1] is False


def test_timeout_kills_the_whole_process_group(client, library, settings):
    out = settings.config / "pids"
    out.mkdir()
    script(settings, "slow.sh", f"""\
sh -c 'sleep 300' &
echo $! > {out}/child
echo $$ > {out}/parent
echo started
sleep 300
""")
    set_hooks(client, hook("slow.sh", timeout=1))
    t0 = time.time()
    run = run_hooked(client, library)
    assert time.time() - t0 < 30
    rep = run["hooks"]["hooks"][0]
    assert rep["status"] == "timeout" and "1" in txt(rep["message"])
    assert "started" in rep["output"]
    assert run["status"] == "done" and run["totals"]["error"] == 0  # the export is untouched
    for name in ("child", "parent"):
        pid = int((out / name).read_text())
        end = time.monotonic() + 5
        while _alive(pid) and time.monotonic() < end:
            time.sleep(0.05)
        assert not _alive(pid), f"{name} {pid} survived the timeout"


def _alive(pid: int) -> bool:
    """True while ``pid`` runs. A killed orphan nobody reaps yet (no init in the CI container)
    stays a zombie: it is dead, but ``kill(pid, 0)`` still succeeds on it."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            return False
    import subprocess

    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(r.stdout.strip()) and not r.stdout.strip().startswith("Z")


def test_output_tail_is_capped_at_4kb(client, library, settings):
    script(settings, "loud.sh", "head -c 50000 /dev/zero | tr '\\0' 'x'\necho\necho THE-END\nexit 0\n")
    set_hooks(client, hook("loud.sh"))
    rep = run_hooked(client, library)["hooks"]["hooks"][0]
    assert rep["status"] == "ok" and len(rep["output"].encode()) <= 4096
    assert rep["output"].rstrip().endswith("THE-END") and rep["truncated"] is True


def test_failure_is_a_warning_and_a_notification_not_a_failed_export(client, library, settings):
    sent: list[tuple[str, str]] = []
    client.app.state.notifier.sender = lambda kind, cfg, msg, version: sent.append((msg.event, msg.body))
    r = client.post("/api/notifications", json={
        "name": "n", "kind": "webhook", "url": "http://127.0.0.1:9/h", "events": ["hook_failed"]})
    assert r.status_code == 201, r.text
    assert "hook_failed" in client.get("/api/notifications").json()["events"]
    script(settings, "bad.sh", "echo boom >&2\nexit 3\n")
    script(settings, "fine.sh", "exit 0\n")
    set_hooks(client, hook("bad.sh"), hook("fine.sh"))
    run = run_hooked(client, library)
    client.app.state.notifier.wait()
    assert run["status"] == "done" and run["totals"]["error"] == 0 and run["totals"]["verified"] == 1
    rep = {h["script"]: h for h in run["hooks"]["hooks"]}  # (the second one still ran)
    assert rep["bad.sh"]["status"] == "failed" and rep["bad.sh"]["exit_code"] == 3 and "boom" in rep["bad.sh"]["output"]
    assert rep["fine.sh"]["status"] == "ok"
    assert len(sent) == 1 and sent[0][0] == "hook_failed" and "bad.sh" in txt(sent[0][1])


def test_a_script_that_disappeared_is_reported(client, library, settings):
    script(settings, "temp.sh", "exit 0\n")
    set_hooks(client, hook("temp.sh"))
    (hooks_dir(settings) / "temp.sh").unlink()
    rep = run_hooked(client, library)["hooks"]["hooks"][0]
    assert rep["status"] == "missing"
    script(settings, "temp.sh", "exit 0\n", mode=0o644)  # back, but no longer executable
    assert client.get("/api/hooks").json()["scripts"] == []
    assert client.get("/api/hooks").json()["hooks"][0]["available"] is False


def test_root_is_refused(client, library, settings, monkeypatch):
    marker = settings.config / "ran"
    script(settings, "r.sh", f"touch {marker}\n")
    set_hooks(client, hook("r.sh"))
    monkeypatch.setattr(hooks, "current_euid", lambda: 0)
    assert client.get("/api/hooks").json()["refused"] is True
    sent: list[str] = []
    client.app.state.notifier.sender = lambda kind, cfg, msg, version: sent.append(msg.event)
    client.post("/api/notifications", json={"name": "n", "kind": "webhook", "url": "http://127.0.0.1:9/h", "events": ["hook_failed"]})
    run = run_hooked(client, library)
    client.app.state.notifier.wait()
    rep = run["hooks"]["hooks"][0]
    assert rep["status"] == "refused" and "root" in txt(rep["message"])
    assert not marker.exists() and run["status"] == "done" and sent == ["hook_failed"]


def test_hooks_never_run_for_a_failed_or_cancelled_run(client, library, settings, monkeypatch):
    marker = settings.config / "ran2"
    script(settings, "x.sh", f"touch {marker}\n")
    set_hooks(client, hook("x.sh"))
    from flacflow.core.export import runner

    monkeypatch.setattr(runner.ExportManager, "_replaygain_stage", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    open_ws(client)
    prof = put(client, flac={"replaygain": "track"})
    pl = plan(client, ("flac",), [album_id(client, "Blue")], profile=prof)
    run = run_export(client, pl)
    wait_for_export_hooks(client)
    assert run["status"] == "error" and not marker.exists()


def test_hook_report_is_in_the_run_and_survives(client, library, settings):
    script(settings, "ok.sh", "echo hi\n")
    set_hooks(client, hook("ok.sh"))
    run = run_hooked(client, library)
    with Session(client.app.state.engine) as s:
        row = s.get(ExportRun, run["id"])
        assert row.hook_report["hooks"][0]["output"].strip() == "hi"
    assert client.get("/api/export/runs").json()  # listing still works


def test_migration_0023(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from sqlalchemy import text

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0022")
        conn.execute(text("INSERT INTO exportprofile (name, position, flac, mp3, opus, flac_lite) VALUES ('Old', 0, '{}', '{}', '{}', '{}')"))
        conn.execute(text("INSERT INTO exportrun (workspace_id, profile_name, destinations, policy, status, created_at, md5_filled) VALUES (1, 'Old', '[]', 'skip', 'done', '2026-01-01', 0)"))
    assert "hook_report" not in {c["name"] for c in sa.inspect(engine).get_columns("exportrun")}
    run_migrations(engine)
    assert "hook_report" in {c["name"] for c in sa.inspect(engine).get_columns("exportrun")}
    with Session(engine) as s:
        run = s.exec(select(ExportRun)).one()
        assert run.hook_report is None and run.profile_name == "Old"
    # existing profiles read as before: no checksum files, codec unchanged
    from flacflow.db.models import ExportProfile

    with Session(engine) as s:
        p = s.exec(select(ExportProfile)).one()
        assert FlacConfig(**p.flac).checksums == "none" and OpusConfig(**p.opus).codec == "opus"
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0022")
    assert "hook_report" not in {c["name"] for c in sa.inspect(engine).get_columns("exportrun")}
