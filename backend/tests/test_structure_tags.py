"""Apply structure and tags (DESIGN 18.3): pairing, tag update from the processed FLACs, structure."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import jpeg_bytes
from fastapi.testclient import TestClient
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3, TXXX
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PIL import Image
from test_cleanup import album_id, open_ws
from test_export import plan, run_export
from test_restructure import wait_idle, wait_job

from flacflow.core import structure_tags as st
from flacflow.core.export import lossy_encoder
from flacflow.core.export.profiles import FlacLiteConfig, Mp3Config, OpusConfig
from flacflow.main import create_app
from flacflow.settings import Settings

needs_opus = pytest.mark.skipif(lossy_encoder.encoder_missing("opus") is not None, reason="no libopus")
needs_aac = pytest.mark.skipif(lossy_encoder.encoder_missing("aac") is not None, reason="no aac")


@pytest.fixture
def sset(tmp_path: Path) -> Settings:
    (tmp_path / "source").mkdir()
    return Settings(
        source=tmp_path / "source", export_flac=tmp_path / "export" / "flac", export_mp3=tmp_path / "export" / "mp3",
        export_roots=str(tmp_path / "export"), config=tmp_path / "config",
    )


@pytest.fixture
def sclient(sset: Settings):
    with TestClient(create_app(sset)) as c:
        yield c


@pytest.fixture
def lib(sset: Settings, make_flac) -> Path:
    """A two-disc album (Night, 4 tracks, a 64 px cover)."""
    s = sset.source / "Acquisti" / "OTOTOY" / "Night"
    cover = jpeg_bytes()
    for disc in (1, 2):
        for n in (1, 2):
            make_flac(
                s / f"{disc}_{n:02d}_T{disc}{n}.flac",
                [("Artist", "Yuki"), ("ALBUM", "Night"), ("TITLE", f"T{disc}{n}"), ("DISCNUMBER", str(disc)),
                 ("TRACKNUMBER", f"{n}/2")],
                cover=cover,
            )
    return s


def phone(sset: Settings) -> Path:
    return sset.export_flac.parent / "phone"


def lite(sset: Settings) -> Path:
    return sset.export_flac.parent / "lite"


def set_profile(client: TestClient, sset: Settings, **over: dict) -> dict:
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    body = {
        "name": "Standard",
        "flac": {**prof["flac"], "extra_files": False, **over.get("flac", {})},
        "mp3": {**prof["mp3"], **over.get("mp3", {})},
        "opus": {**prof["opus"], "enabled": True, "base_path": str(phone(sset)), **over.get("opus", {})},
        "flac_lite": {**prof["flac_lite"], "enabled": True, "base_path": str(lite(sset)), **over.get("flac_lite", {})},
    }
    r = client.put(f"/api/export-profiles/{prof['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def exported(client: TestClient, sset: Settings, dests=("flac", "mp3"), **over: dict) -> dict:
    """Open the workspace and export the album to ``dests`` with the (modified) Standard profile."""
    prof = set_profile(client, sset, **over)
    open_ws(client)
    pl = plan(client, dests, [album_id(client, "Night")], profile=prof)
    assert pl["ok"], pl
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0, run
    return prof


def body(prof: dict, sset: Settings, derived=("mp3",), tags=True, structure=False, **extra) -> dict:
    paths = {"mp3": sset.export_mp3, "opus": phone(sset), "flac_lite": lite(sset)}
    return {
        "profile_id": prof["id"], "flac_path": str(sset.export_flac),
        "derived": [{"destination": d, "path": str(paths[d])} for d in derived],
        "update_tags": tags, "apply_structure": structure, **extra,
    }


def preview(client: TestClient, b: dict) -> dict:
    r = client.post("/api/restructure/preview", json=b)
    assert r.status_code == 202, r.text
    wait_idle(client)
    r = client.get("/api/restructure/preview")
    assert r.status_code == 200, r.text
    return r.json(raw=True)


def ids_of(pv: dict, kind: str | None = None) -> list[str]:
    return [f["id"] for a in pv["albums"] for f in a["files"] if f["id"] and (kind is None or f["kind"] == kind)]


def apply(client: TestClient, b: dict, pv: dict, ids: list[str] | None = None) -> dict:
    r = client.post("/api/restructure", json={**b, "token": pv["token"], "items": ids if ids is not None else ids_of(pv)})
    assert r.status_code == 202, r.text
    return wait_job(client)


def pcm_md5(path: Path) -> str:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "md5", "-"],
                         capture_output=True, text=True, check=True).stdout
    return out.strip()


def flac_of(sset: Settings, title: str) -> Path:
    return next(sset.export_flac.rglob(f"*. {title}.flac"))


def mp3_of(sset: Settings, title: str) -> Path:
    return next(sset.export_mp3.rglob(f"*. {title}.mp3"))


def set_flac_tag(path: Path, key: str, *values: str) -> None:
    f = FLAC(path)
    f[key] = list(values)
    f.save()


def fftmps(root: Path) -> list[Path]:
    return list(root.rglob(".fftmp-*"))


# ------------------------------------------------------------------ request validation


def test_request_validation(sclient, lib, sset):
    prof = exported(sclient, sset)
    r = sclient.post("/api/restructure/preview", json=body(prof, sset, tags=False, structure=False))
    assert r.status_code == 400
    r = sclient.post("/api/restructure/preview", json=body(prof, sset, derived=(), tags=True))
    assert r.status_code == 400  # tags need a derived folder
    b = body(prof, sset)
    b["derived"][0]["path"] = str(sset.export_flac / "Yuki")  # inside the FLAC folder
    assert sclient.post("/api/restructure/preview", json=b).status_code == 400
    b["derived"][0]["path"] = "/nowhere"
    assert sclient.post("/api/restructure/preview", json=b).status_code == 400
    assert sclient.post("/api/restructure/preview", json={"profile_id": 999, "flac_path": str(sset.export_flac),
                                                          "apply_structure": True}).status_code == 400
    assert sclient.post("/api/restructure/preview", json={"path": str(sset.export_flac)}).status_code in (400, 422)


def test_structure_uses_retained_names_from_international_flac(sclient, lib, sset):
    track = next(lib.glob("1_01*.flac"))
    set_flac_tag(track, "TITLE_INTL", "Translated title")
    exported(sclient, sset, flac={"intl_titles": "intl_keep"}, mp3={"intl_titles": "off"})
    source = flac_of(sset, "Translated title")
    old = mp3_of(sset, "T11")
    assert FLAC(source)["TITLE_ORIGINAL"] == ["T11"]
    assert "TITLE_INTL" not in FLAC(source)
    audio = pcm_md5(old)
    prof = set_profile(sclient, sset, flac={"intl_titles": "intl_keep"}, mp3={
        "intl_titles": "intl_both", "template": "{album}/{track:02}. {title} ({title_orig})",
    })
    request = body(prof, sset, structure=True)
    planned = preview(sclient, request)
    assert planned["totals"]["pairs"] == 4
    assert planned["totals"]["tags"] == 1
    report = apply(sclient, request, planned)
    assert report["totals"]["tags_written"] == 1
    updated = next(sset.export_mp3.rglob("*. Translated title (T11).mp3"))
    assert not old.exists()
    assert pcm_md5(updated) == audio
    tags = ID3(updated)
    assert tags["TIT2"].text == ["Translated title"]
    assert tags["TXXX:TITLE_ORIGINAL"].text == ["T11"]
    assert tags["TXXX:TITLE_INTL"].text == ["Translated title"]
    assert preview(sclient, request)["totals"]["tags"] == 0


# ------------------------------------------------------------------ pairing


def test_pairs_by_path_and_everything_is_up_to_date(sclient, lib, sset):
    prof = exported(sclient, sset)
    b = body(prof, sset)
    pv = preview(sclient, b)
    t = pv["totals"]
    assert (t["pairs"], t["tags"], t["tags_uptodate"], t["unmatched"], t["flacs_without"]) == (4, 0, 4, 0, 0)
    files = [f for a in pv["albums"] for f in a["files"]]
    assert {f["kind"] for f in files} == {"uptodate"} and {f["paired"] for f in files} == {"path"}
    assert pv["albums"][0]["label"] == "Yuki — Night"


def test_unmatched_in_both_directions_and_ambiguous(sclient, lib, sset):
    prof = exported(sclient, sset)
    mp3_of(sset, "T12").unlink()  # a FLAC without a counterpart
    flac_of(sset, "T21").unlink()  # an MP3 whose FLAC is gone
    # a copy of T11 in another place: same tags as T11 -> the FLAC is claimed twice
    dup = sset.export_mp3 / "stray" / "copy.mp3"
    dup.parent.mkdir()
    shutil.copyfile(mp3_of(sset, "T11"), dup)
    pv = preview(sclient, body(prof, sset))
    assert {u["path"].rsplit("/", 1)[-1] for u in pv["unmatched"]} == {"copy.mp3", "01. T11.mp3", "01. T21.mp3"}
    reasons = {u["path"].rsplit("/", 1)[-1]: u["reason"]["code"] for u in pv["unmatched"]}
    assert reasons["copy.mp3"] == "restructure.reason_ambiguous" and reasons["01. T11.mp3"] == "restructure.reason_ambiguous"
    assert reasons["01. T21.mp3"] == "restructure.reason_none"
    assert [f["path"].rsplit("/", 1)[-1] for f in pv["flacs_without"]] == ["01. T11.flac", "02. T12.flac"]  # (T11 is claimed twice: left alone)
    assert pv["totals"]["pairs"] == 1  # only T22 is a clean pair


def test_pairs_by_tags_after_a_template_change_and_moves_by_the_new_template(sclient, lib, sset):
    prof = exported(sclient, sset)
    new_tpl = "{artist}/Album - {album}/{multidisc?{disc}-}{track:02} {title}"
    prof = set_profile(sclient, sset, mp3={"template": new_tpl}, flac={"template": new_tpl})
    mp3_dir = mp3_of(sset, "T11").parent.parent  # .../Yuki/Night
    (mp3_dir / "cover.jpg").write_bytes(jpeg_bytes())
    (mp3_dir / "Night.m3u8").write_text("Disc 1/01. T11.mp3\n", encoding="utf-8")
    lrc = mp3_of(sset, "T11").with_suffix(".lrc")
    lrc.write_text("[00:01.00]x\n", encoding="utf-8")
    b = body(prof, sset, tags=True, structure=True)
    pv = preview(sclient, b)
    files = [f for a in pv["albums"] for f in a["files"]]
    assert {f["paired"] for f in files if f["kind"] != "move"} == {"tags"}  # the old paths no longer match
    assert sum(1 for f in files if f["kind"] == "move" and f["root"] == "flac") == 4
    assert sum(1 for f in files if f["kind"] == "move" and f["root"] == "mp3") == 4
    rep = apply(sclient, b, pv)
    assert rep["totals"]["moved"] == 8 and rep["totals"]["failed"] == 0
    got = {p.relative_to(sset.export_mp3).as_posix() for p in sset.export_mp3.rglob("*") if p.is_file()}
    assert got == {
        "Yuki/Album - Night/1-01 T11.mp3", "Yuki/Album - Night/1-02 T12.mp3", "Yuki/Album - Night/2-01 T21.mp3",
        "Yuki/Album - Night/2-02 T22.mp3", "Yuki/Album - Night/1-01 T11.lrc", "Yuki/Album - Night/cover.jpg",
        "Yuki/Album - Night/Night.m3u8",
    }
    assert (sset.export_mp3 / "Yuki/Album - Night/Night.m3u8").read_text(encoding="utf-8") == "1-01 T11.mp3\n"
    assert sorted(p.name for p in sset.export_flac.rglob("*.flac")) == [
        "1-01 T11.flac", "1-02 T12.flac", "2-01 T21.flac", "2-02 T22.flac"]
    assert not list(sset.export_mp3.glob("Yuki/Night"))  # the emptied folders are gone


def test_structure_only_without_derived_uses_the_profile_template(sclient, lib, sset):
    prof = exported(sclient, sset, dests=("flac",))
    prof = set_profile(sclient, sset, flac={"template": "{artist}/{album}/{multidisc?{disc}-}{track:02}"})
    b = body(prof, sset, derived=(), tags=False, structure=True)
    pv = preview(sclient, b)
    assert pv["totals"]["movable"] == 4 and pv["totals"]["tags"] == 0
    rep = apply(sclient, b, pv)
    assert rep["totals"]["moved"] == 4
    assert {p.name for p in sset.export_flac.rglob("*.flac")} == {"1-01.flac", "1-02.flac", "2-01.flac", "2-02.flac"}


def two_albums(sset: Settings, make_flac) -> None:
    cover = jpeg_bytes()
    for album, art in (("Night", "Yuki"), ("Day", "Yuki")):
        for n in (1, 2):
            make_flac(
                sset.source / "Acquisti" / album / f"{n:02d}.flac",
                [("ARTIST", art), ("ALBUM", album), ("TITLE", f"{album}{n}"), ("TRACKNUMBER", f"{n}/2")],
                cover=cover,
            )


def export_both(client: TestClient, sset: Settings) -> dict:
    prof = set_profile(client, sset)
    open_ws(client)
    pl = plan(client, ("flac", "mp3"), None, profile=prof)
    assert pl["ok"], pl
    assert run_export(client, pl)["totals"]["error"] == 0
    return prof


NEW_TPL = "{artist}/Album - {album}/{track:02} {title}"


def test_album_subfolder_moves_outside_the_chosen_folder(sclient, sset, make_flac):
    two_albums(sset, make_flac)
    prof = export_both(sclient, sset)
    old = {r: sset.export_mp3 / r for r in ("Yuki/Night", "Yuki/Day")}
    (old["Yuki/Night"] / "cover.jpg").write_bytes(jpeg_bytes())
    (old["Yuki/Night"] / "01. Night1.lrc").write_text("[00:01.00]x\n", encoding="utf-8")
    (old["Yuki/Night"] / "Night.m3u8").write_text("01. Night1.mp3\n", encoding="utf-8")
    prof = set_profile(sclient, sset, mp3={"template": NEW_TPL}, flac={"template": NEW_TPL})
    day_before = {p.name for p in old["Yuki/Day"].iterdir()}
    b = body(prof, sset, tags=False, structure=True)
    b["flac_path"] = str(sset.export_flac / "Yuki" / "Night")
    b["derived"][0]["path"] = str(old["Yuki/Night"])
    pv = preview(sclient, b)
    assert pv["totals"]["conflicts"] == 0 and pv["totals"]["movable"] == 4
    rep = apply(sclient, b, pv)
    assert rep["totals"]["moved"] == 4 and rep["totals"]["failed"] == 0
    assert sorted(p.name for p in (sset.export_flac / "Yuki" / "Album - Night").glob("*.flac")) == ["01 Night1.flac", "02 Night2.flac"]
    new_mp3 = sset.export_mp3 / "Yuki" / "Album - Night"
    assert sorted(p.name for p in new_mp3.iterdir()) == [
        "01 Night1.lrc", "01 Night1.mp3", "02 Night2.mp3", "Night.m3u8", "cover.jpg"]
    assert (new_mp3 / "Night.m3u8").read_text(encoding="utf-8") == "01 Night1.mp3\n"
    assert not old["Yuki/Night"].exists() and not (sset.export_flac / "Yuki" / "Night").exists()
    assert {p.name for p in old["Yuki/Day"].iterdir()} == day_before  # the other album is untouched
    assert (sset.export_flac / "Yuki" / "Day").is_dir()


def test_a_target_taken_on_disk_outside_the_folder_is_a_conflict(sclient, sset, make_flac):
    two_albums(sset, make_flac)
    prof = export_both(sclient, sset)
    prof = set_profile(sclient, sset, flac={"template": NEW_TPL})
    taken = sset.export_flac / "yuki" / "ALBUM - NIGHT" / "01 NIGHT1.FLAC"  # other case spelling
    taken.parent.mkdir(parents=True)
    taken.write_bytes(b"x")
    blocker = sset.export_flac / "Yuki" / "Album - Night" / "02 Night2.flac"
    b = body(prof, sset, derived=(), tags=False, structure=True)
    b["flac_path"] = str(sset.export_flac / "Yuki" / "Night")
    pv = preview(sclient, b)
    assert pv["totals"]["conflicts"] == 1 and pv["totals"]["movable"] == 1  # only the taken name is refused
    assert pv["conflicts"][0]["path"].endswith("Night1.flac") and pv["conflicts"][0]["reason"]["code"] == "restructure.conflict_file"
    before = sorted(p.name for p in (sset.export_flac / "Yuki" / "Night").iterdir())
    # a file where a folder must go
    taken.unlink()
    taken.parent.rmdir()
    (sset.export_flac / "Yuki" / "Album - Night").write_bytes(b"f")
    pv = preview(sclient, b)
    assert pv["totals"]["conflicts"] == 2 and pv["conflicts"][0]["reason"]["code"] == "restructure.conflict_isfile"
    assert not blocker.exists()
    assert sorted(p.name for p in (sset.export_flac / "Yuki" / "Night").iterdir()) == before


# ------------------------------------------------------------------ tag update


def test_mp3_outdated_artistsort_is_rewritten_and_the_audio_is_untouched(sclient, lib, sset):
    prof = exported(sclient, sset)
    t11, t12 = mp3_of(sset, "T11"), mp3_of(sset, "T12")
    id3 = ID3(t11)
    id3.add(TXXX(encoding=3, desc="ARTISTSORT", text=["old"]))
    id3.save(t11)
    set_flac_tag(flac_of(sset, "T11"), "ARTISTSORT", "Yuki, S")
    before = {p: (pcm_md5(p), p.stat().st_mtime_ns) for p in (t11, t12)}
    pv = preview(sclient, body(prof, sset))
    assert pv["totals"]["tags"] == 1 and pv["totals"]["tags_uptodate"] == 3
    (entry,) = [f for a in pv["albums"] for f in a["files"] if f["kind"] == "tags"]
    ops = {(c["op"], c["key"]) for c in entry["changes"]}
    assert ("add", "TSOP") in ops and ("remove", "TXXX:ARTISTSORT") in ops and entry["cover_changed"] is False
    rep = apply(sclient, body(prof, sset), pv)
    assert rep["totals"]["tags_written"] == 1 and rep["totals"]["tags_failed"] == 0
    got = ID3(t11)
    assert got["TSOP"].text == ["Yuki, S"] and "TXXX:ARTISTSORT" not in got
    assert pcm_md5(t11) == before[t11][0]  # audio frames untouched
    assert t12.stat().st_mtime_ns == before[t12][1]  # up to date: not rewritten
    assert not fftmps(sset.export_mp3)
    again = preview(sclient, body(prof, sset))
    assert again["totals"]["tags"] == 0 and again["totals"]["tags_uptodate"] == 4


def test_id3_v23_profile_writes_tyer_and_tdat(sclient, lib, sset):
    prof = exported(sclient, sset)
    set_flac_tag(flac_of(sset, "T11"), "DATE", "2019-05-17")
    enc_id = prof["mp3"]["encoder_profile_id"]
    enc = next(e for e in sclient.get("/api/encoder-profiles").json() if e["id"] == enc_id)
    enc = {k: v for k, v in enc.items() if k != "id"}
    assert sclient.put(f"/api/encoder-profiles/{enc_id}", json={**enc, "id3_version": "2.3"}).status_code == 200
    pv = preview(sclient, body(prof, sset))
    assert pv["totals"]["tags"] == 4  # every file changes version
    entry = next(f for a in pv["albums"] for f in a["files"] if f["kind"] == "tags" and f["path"].endswith("01. T11.mp3"))
    assert any(c["key"] == "ID3 version" for c in entry["changes"])
    rep = apply(sclient, body(prof, sset), pv)
    assert rep["totals"]["tags_written"] == 4, rep
    f = ID3(mp3_of(sset, "T11"), translate=False)
    assert tuple(f.version) == (2, 3, 0) and f["TYER"].text == ["2019"] and f["TDAT"].text == ["1705"]
    assert preview(sclient, body(prof, sset))["totals"]["tags"] == 0


@needs_aac
def test_mp4_gets_sort_and_compilation_atoms(sclient, lib, sset):
    prof = exported(sclient, sset, ("flac", "opus"), opus={"codec": "aac"})
    set_flac_tag(flac_of(sset, "T11"), "ARTISTSORT", "Yuki, S")
    set_flac_tag(flac_of(sset, "T11"), "COMPILATION", "1")
    b = body(prof, sset, derived=("opus",))
    pv = preview(sclient, b)
    assert pv["totals"]["tags"] == 1
    target = next(phone(sset).rglob("01. T11.m4a"))
    before = pcm_md5(target)
    rep = apply(sclient, b, pv)
    assert rep["totals"]["tags_written"] == 1, rep
    atoms = MP4(target).tags
    assert atoms["soar"] == ["Yuki, S"] and atoms["cpil"] is True
    assert pcm_md5(target) == before


@needs_opus
def test_opus_vorbis_comments_and_r128_follow_the_flac(sclient, lib, sset):
    prof = exported(sclient, sset, ("flac", "opus"), opus={"codec": "opus", "replaygain": "album"})
    set_flac_tag(flac_of(sset, "T11"), "ARTISTSORT", "Yuki, S")
    f = flac_of(sset, "T11")
    set_flac_tag(f, "REPLAYGAIN_TRACK_GAIN", "-3.00 dB")
    set_flac_tag(f, "REPLAYGAIN_ALBUM_GAIN", "-2.00 dB")
    set_flac_tag(f, "REPLAYGAIN_TRACK_PEAK", "0.9")
    b = body(prof, sset, derived=("opus",))
    pv = preview(sclient, b)
    assert pv["totals"]["tags"] >= 1
    rep = apply(sclient, b, pv)
    assert rep["totals"]["tags_failed"] == 0, rep
    tags = {k.upper(): v for k, v in OggOpus(next(phone(sset).rglob("01. T11.opus"))).tags}
    assert tags["ARTISTSORT"] == "Yuki, S"
    assert tags["R128_TRACK_GAIN"] == str(round((-3.0 - 5.0) * 256)) and tags["R128_ALBUM_GAIN"] == str(round(-7.0 * 256))
    assert not any(k.startswith("REPLAYGAIN") for k in tags)
    assert preview(sclient, b)["totals"]["tags"] == 0


def test_flac_lite_tags_follow_the_flac(sclient, lib, sset):
    prof = exported(sclient, sset, ("flac", "flac_lite"))
    set_flac_tag(flac_of(sset, "T11"), "ARTISTSORT", "Yuki, S")
    b = body(prof, sset, derived=("flac_lite",))
    pv = preview(sclient, b)
    assert pv["totals"]["tags"] == 1
    target = next(lite(sset).rglob("01. T11.flac"))
    before = pcm_md5(target)
    assert apply(sclient, b, pv)["totals"]["tags_written"] == 1
    assert FLAC(target)["ARTISTSORT"] == ["Yuki, S"] and pcm_md5(target) == before
    assert preview(sclient, b)["totals"]["tags"] == 0


def test_cover_comes_from_the_flac_with_the_profile_resize(sclient, lib, sset):
    prof = exported(sclient, sset, mp3={"cover_mode": "max", "cover_max_px": 500})
    buf = io.BytesIO()
    Image.new("RGB", (1200, 1200), (10, 120, 200)).save(buf, "JPEG")
    f = FLAC(flac_of(sset, "T11"))
    f.clear_pictures()
    p = Picture()
    p.type, p.mime, p.data, p.width, p.height, p.depth = 3, "image/jpeg", buf.getvalue(), 1200, 1200, 24
    f.add_picture(p)
    f.save()
    b = body(prof, sset)
    pv = preview(sclient, b)
    (entry,) = [f for a in pv["albums"] for f in a["files"] if f["kind"] == "tags"]
    assert entry["cover_changed"] is True and entry["changes"] == []
    assert apply(sclient, b, pv)["totals"]["tags_written"] == 1
    apic = next(iter(ID3(mp3_of(sset, "T11")).getall("APIC")))
    assert Image.open(io.BytesIO(apic.data)).size == (500, 500)
    assert preview(sclient, b)["totals"]["tags"] == 0


# ------------------------------------------------------------------ safety


def test_a_failed_write_leaves_the_original_and_the_others_go_on(sclient, lib, sset, monkeypatch):
    prof = exported(sclient, sset)
    for t in ("T11", "T12"):
        set_flac_tag(flac_of(sset, t), "ARTISTSORT", "Yuki, S")
    t11 = mp3_of(sset, "T11")
    original = t11.read_bytes()
    real = st.write_id3

    calls: list[str] = []

    def flaky(path, id3, *a, **kw):  # noqa: ANN001, ANN002, ANN003
        calls.append(path.name)
        if len(calls) == 1:
            raise OSError("disk full")
        return real(path, id3, *a, **kw)

    monkeypatch.setattr(st, "write_id3", flaky)
    b = body(prof, sset)
    pv = preview(sclient, b)
    rep = apply(sclient, b, pv)
    assert rep["totals"]["tags_failed"] == 1 and rep["totals"]["tags_written"] == 1
    failed = next(f for f in rep["files"] if f["status"] == "failed")
    assert failed["kind"] == "tags" and failed["error"]
    assert not fftmps(sset.export_mp3)
    # whichever file failed is byte-identical to before; the other one was rewritten
    untouched = [p for p in (t11, mp3_of(sset, "T12")) if "TSOP" not in ID3(p)]
    assert len(untouched) == 1
    if untouched[0] == t11:
        assert t11.read_bytes() == original


def test_a_file_that_fails_verification_is_not_replaced(sclient, lib, sset, monkeypatch):
    prof = exported(sclient, sset)
    set_flac_tag(flac_of(sset, "T11"), "ARTISTSORT", "Yuki, S")
    t11 = mp3_of(sset, "T11")
    original = t11.read_bytes()
    monkeypatch.setattr(st.V, "verify_mp3", lambda *a, **k: (False, "boom"))
    b = body(prof, sset)
    rep = apply(sclient, b, preview(sclient, b))
    assert rep["totals"]["tags_failed"] == 1 and t11.read_bytes() == original and not fftmps(sset.export_mp3)


def test_a_stale_plan_is_refused(sclient, lib, sset):
    prof = exported(sclient, sset)
    set_flac_tag(flac_of(sset, "T11"), "ARTISTSORT", "Yuki, S")
    b = body(prof, sset)
    pv = preview(sclient, b)
    p = mp3_of(sset, "T22")  # a derived root changed since the preview
    os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 5_000_000_000))
    r = sclient.post("/api/restructure", json={**b, "token": pv["token"], "items": ids_of(pv)})
    assert r.status_code == 409
    assert sclient.post("/api/restructure", json={**b, "token": "x", "items": ids_of(pv)}).status_code == 409


def test_unknown_or_empty_selection_is_refused(sclient, lib, sset):
    prof = exported(sclient, sset)
    set_flac_tag(flac_of(sset, "T11"), "ARTISTSORT", "Yuki, S")
    b = body(prof, sset)
    pv = preview(sclient, b)
    assert sclient.post("/api/restructure", json={**b, "token": pv["token"], "items": ["tags:mp3:nope.mp3"]}).status_code == 400
    assert sclient.post("/api/restructure", json={**b, "token": pv["token"], "items": []}).status_code == 400


def test_deselected_items_are_left_alone(sclient, lib, sset):
    prof = exported(sclient, sset)
    for t in ("T11", "T12"):
        set_flac_tag(flac_of(sset, t), "ARTISTSORT", "Yuki, S")
    b = body(prof, sset)
    pv = preview(sclient, b)
    ids = ids_of(pv, "tags")
    assert len(ids) == 2
    rep = apply(sclient, b, pv, ids[:1])
    assert rep["totals"]["tags_written"] == 1
    assert preview(sclient, b)["totals"]["tags"] == 1


# ------------------------------------------------------------------ units


def test_wanted_tags_replaygain_follows_the_destination_mode():
    flac = {"TITLE": ["x"], "REPLAYGAIN_TRACK_GAIN": ["-3.00 dB"], "REPLAYGAIN_TRACK_PEAK": ["0.5"],
            "REPLAYGAIN_ALBUM_GAIN": ["-2.00 dB"], "REPLAYGAIN_ALBUM_PEAK": ["0.7"],
            "REPLAYGAIN_REFERENCE_LOUDNESS": ["-18 LUFS"], "SYNCEDLYRICS": ["[00:01.00]a"]}
    off = st.wanted_tags(flac, Mp3Config(replaygain="off"))
    assert set(off) == {"TITLE"}
    trk = st.wanted_tags(flac, Mp3Config(replaygain="track"))
    assert set(trk) == {"TITLE", "REPLAYGAIN_TRACK_GAIN", "REPLAYGAIN_TRACK_PEAK"}
    alb = st.wanted_tags(flac, FlacLiteConfig(replaygain="album"))
    assert "REPLAYGAIN_ALBUM_GAIN" in alb and "REPLAYGAIN_REFERENCE_LOUDNESS" not in alb and "SYNCEDLYRICS" not in alb
    op = st.wanted_tags(flac, OpusConfig(codec="opus", replaygain="album"))
    assert op["R128_TRACK_GAIN"] == ["-2048"] and op["R128_ALBUM_GAIN"] == [str(round(-7 * 256))]
    assert not any(k.startswith("REPLAYGAIN") for k in op)
    aac = st.wanted_tags(flac, OpusConfig(codec="aac", replaygain="track"))
    assert "REPLAYGAIN_TRACK_GAIN" in aac and "R128_TRACK_GAIN" not in aac
    # a FLAC without ReplayGain: nothing to copy, nothing invented
    assert set(st.wanted_tags({"TITLE": ["x"]}, OpusConfig(codec="opus", replaygain="track"))) == {"TITLE"}


def test_progress_phases_are_reported(sclient, lib, sset):
    prof = exported(sclient, sset)
    r = sclient.post("/api/restructure/preview", json=body(prof, sset))
    assert r.status_code == 202
    seen = set()
    end = time.time() + 30
    while time.time() < end:
        s = sclient.get("/api/restructure").json()
        seen.add(s["phase"])
        if not s["running"]:
            break
    assert seen <= {"scan", "pair", "plan"} and sclient.get("/api/restructure/preview").status_code == 200
