"""Lossy sources (MP3 / AAC / Opus / Ogg) loaded as they are, tagged and exported without re-encoding (DESIGN 18.15)."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pytest
import srcfmt as S
from conftest import hash_tree, jpeg_bytes
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from test_cleanup import album_id, open_ws
from test_export import plan, run_export
from test_integrity import wait_integrity

from flacflow.core import lossy
from flacflow.core.export import verify as V
from flacflow.core.export.images import PreparedImage
from flacflow.core.export.lossy_copy import strip_gain_tags, write_lossy_copy
from flacflow.core.scan import scan_tree
from flacflow.settings import DEFAULT_DISC_REGEX

COVER = jpeg_bytes((10, 120, 200))


def tr(n: int, title: str, album: str, **extra: str) -> dict[str, str]:
    return {"title": title, "artist": "Mira", "album": album, "track": f"{n}/2", "date": "2023", **extra}


@pytest.fixture(autouse=True)
def phone_root(settings) -> Path:
    """An export root of its own for the phone destination (next to the FLAC and MP3 ones)."""
    phone = settings.export_flac.parent / "phone"
    settings.export_roots = ",".join([str(settings.export_flac), str(settings.export_mp3), str(phone)])
    return phone


@pytest.fixture
def lib(settings) -> Path:
    """One album per lossy format, one with a FLAC next to an MP3, in ``Acquisti``."""
    a = settings.source / "Acquisti"
    for n, t in enumerate(("Sun", "Moon"), 1):
        S.make_mp3(a / "Amazon" / "Pop MP3" / f"{n:02d} {t}.mp3", tr(n, t, "Pop MP3", **{"txxx:replaygain_track_gain": "-6.50 dB"}),
                   cover=COVER, freq=300 + n * 50)
        S.make_m4a(a / "Apple" / "Pop AAC" / f"{n:02d} {t}.m4a", codec="aac", tags=tr(n, t, "Pop AAC"), cover=COVER)
        S.make_opus(a / "Bandcamp" / "Pop Opus" / f"{n:02d} {t}.opus", {"TITLE": t, "ARTIST": "Mira", "ALBUM": "Pop Opus", "TRACKNUMBER": str(n), "DATE": "2023"}, cover=COVER)
        S.make_vorbis(a / "Odd" / "Pop Vorbis" / f"{n:02d} {t}.ogg", tr(n, t, "Pop Vorbis"))
    return a


def tracks(client) -> dict[str, dict]:
    return {t["filename"]: t for t in client.get("/api/tracks").json()["tracks"]}


def album(client, name: str) -> dict:
    return next(a for a in client.get("/api/albums").json() if a["name"] == name)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def set_phone(client, settings, codec: str, **extra) -> dict:
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    lite = settings.export_flac.parent / "lite"
    settings.export_roots += f",{lite}"
    body = {
        "name": "Standard",
        "flac": {**prof["flac"], "extra_files": False},
        "mp3": prof["mp3"],
        "opus": {**prof["opus"], "enabled": True, "codec": codec, "base_path": str(settings.export_flac.parent / "phone"), **extra},
        "flac_lite": {**prof["flac_lite"], "enabled": True, "base_path": str(lite)},
    }
    r = client.put(f"/api/export-profiles/{prof['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def notes_text(pl: dict) -> list[str]:
    from conftest import txt

    return [txt(n) for n in pl["notes"]]


# ------------------------------------------------------------------ scan


def test_scan_accepts_lossy_sources_and_rejects_unknown(lib, settings):
    S.make_m4a(lib / "Alac" / "01.m4a")
    (lib / "Junk").mkdir()
    for n in ("a.wma", "b.txt", "c.ape", "._d.mp3"):
        (lib / "Junk" / n).write_bytes(b"x")
    names = {a.folder.name: sorted(t.path.name for t in a.tracks) for a in scan_tree(settings.source, DEFAULT_DISC_REGEX)}
    assert names["Pop MP3"] == ["01 Sun.mp3", "02 Moon.mp3"]
    assert names["Pop AAC"] == ["01 Sun.m4a", "02 Moon.m4a"]
    assert names["Pop Opus"] == ["01 Sun.opus", "02 Moon.opus"]
    assert names["Pop Vorbis"] == ["01 Sun.ogg", "02 Moon.ogg"]
    assert names["Alac"] == ["01.m4a"]
    assert "Junk" not in names  # unknown formats and AppleDouble files stay out


# ------------------------------------------------------------------ read: tags, covers, stream facts


def test_read_tags_covers_and_stream_facts(lib):
    p, t, pics = lossy.read_lossy(lib / "Amazon" / "Pop MP3" / "01 Sun.mp3")
    assert (p.codec, p.bitrate, p.mode, p.label) == ("mp3", 320, "cbr", "MP3 320 kbps CBR")
    assert t["TITLE"] == ["Sun"] and t["ARTIST"] == ["Mira"] and t["TRACKNUMBER"] == ["1"] and t["TRACKTOTAL"] == ["2"]
    assert t["DATE"] == ["2023"]  # v2.3 TYER
    assert t["REPLAYGAIN_TRACK_GAIN"] == ["-6.50 dB"]
    assert len(pics) == 1 and pics[0].mime == "image/jpeg" and pics[0].pic_type == 3
    p, t, pics = lossy.read_lossy(lib / "Apple" / "Pop AAC" / "01 Sun.m4a")
    assert p.codec == "aac" and p.label.startswith("AAC ") and t["TITLE"] == ["Sun"] and len(pics) == 1
    p, t, pics = lossy.read_lossy(lib / "Bandcamp" / "Pop Opus" / "01 Sun.opus")
    assert p.codec == "opus" and p.label.startswith("Opus ") and t["TITLE"] == ["Sun"] and len(pics) == 1
    assert "METADATA_BLOCK_PICTURE" not in t
    p, t, pics = lossy.read_lossy(lib / "Odd" / "Pop Vorbis" / "01 Sun.ogg")
    assert p.codec == "vorbis" and p.label.startswith("Vorbis")
    assert t["title"] == ["Sun"] and pics == []


def test_mp3_vbr_preset_and_abr_labels(settings):
    v0 = S.make_mp3(settings.source / "v0.mp3", mode="v0")
    abr = S.make_mp3(settings.source / "abr.mp3", mode="abr")
    assert lossy.read_lossy(v0)[0].label == "MP3 V0"
    assert lossy.read_lossy(abr)[0].label.endswith("ABR")
    assert lossy.format_label("mp3", 320, "cbr") == "MP3 320 kbps CBR"
    assert lossy.format_label("opus", 160) == "Opus 160 kbps"
    assert lossy.format_label("aac", 256) == "AAC 256 kbps"


def test_workspace_loads_lossy_as_they_are(client, lib, settings):
    before = hash_tree(settings.source)
    open_ws(client)
    assert hash_tree(settings.source) == before  # never touched
    ws = client.get("/api/workspace").json()
    assert ws["status"] == "loaded" and ws["track_count"] == 8 and ws["warnings"] == []
    assert not list(settings.staging_dir.rglob("*")) if settings.staging_dir.is_dir() else True  # no staging copy
    t = tracks(client)
    sun = t["01 Sun.mp3"]
    assert sun["lossy"] is True and sun["codec"] == "mp3" and sun["bitrate"] == 320 and sun["bit_depth"] == 0
    assert sun["format_label"] == "MP3 320 kbps CBR" and sun["src_format"] is None
    assert sun["tags"]["TITLE"] == ["Sun"] and sun["original_tags"]["TITLE"] == ["Sun"]
    assert len(sun["pictures"]) == 1
    a = album(client, "Pop MP3")
    assert a["source_kind"] == "lossy" and a["source_summary"] == "MP3 320 kbps CBR" and a["format"] == "MP3 320 kbps CBR"
    assert a["source_formats"] == ["MP3"]
    assert album(client, "Pop Opus")["source_summary"].startswith("Opus")
    codes = {f["key"]: f["tier"] for f in a["findings"]}
    assert codes.get("lossy_no_analysis") == "note" and "mixed_lossy" not in codes


def test_mixed_album_is_flagged_as_a_decision(client, lib, settings, make_flac):
    d = lib / "Mix" / "Half"
    make_flac(d / "01 a.flac", [("ARTIST", "Mira"), ("ALBUM", "Half"), ("TITLE", "a"), ("TRACKNUMBER", "1")])
    S.make_mp3(d / "02 b.mp3", {"title": "b", "artist": "Mira", "album": "Half", "track": "2"})
    open_ws(client)
    a = album(client, "Half")
    assert a["source_kind"] == "mixed" and a["source_summary"] == "FLAC 16 bit/44.1 kHz + MP3 320 kbps CBR"
    f = {x["key"]: x for x in a["findings"]}
    assert f["mixed_lossy"]["tier"] == "decision" and "mixed_format" not in f
    from conftest import txt

    assert txt(f["mixed_lossy"]["message"]) == "Tracce lossless e lossy mescolate"
    # a plain FLAC album has none of this
    assert album(client, "Pop MP3")["source_kind"] == "lossy"


def test_lossless_albums_keep_their_summary(client, library):
    open_ws(client)
    a = album(client, "Night")
    assert a["source_kind"] == "lossless" and a["source_summary"] == "FLAC 16 bit/44.1 kHz" and a["format"] == "FLAC 44.1kHz/16bit"
    assert all(x["key"] not in ("lossy_no_analysis", "mixed_lossy") for x in a["findings"])


# ------------------------------------------------------------------ integrity and analysis


def test_integrity_is_a_full_decode_and_detects_a_corrupt_mp3(client, lib):
    bad = lib / "Amazon" / "Pop MP3" / "02 Moon.mp3"
    data = bytearray(bad.read_bytes())
    data[len(data) // 3 : len(data) // 3 + 3000] = bytes(3000)  # a hole in the middle of the frames
    bad.write_bytes(bytes(data))
    open_ws(client)
    wait_integrity(client)
    t = tracks(client)
    assert t["01 Sun.mp3"]["integrity"]["status"] == "ok"  # no MD5 concept: never "unverifiable"
    assert t["02 Moon.mp3"]["integrity"]["status"] == "corrupt"
    assert all(t[n]["integrity"]["status"] == "ok" for n in ("01 Sun.m4a", "01 Sun.opus", "01 Sun.ogg"))
    assert album(client, "Pop MP3")["integrity"]["corrupt"] == 1


def test_spectral_analysis_is_not_applicable_to_lossy(client, lib, make_flac):
    make_flac(lib / "Fl" / "01 f.flac", [("ARTIST", "Mira"), ("ALBUM", "Fl"), ("TITLE", "f"), ("TRACKNUMBER", "1")])
    open_ws(client)
    r = client.post("/api/analysis/run", json={"all": True})
    assert r.status_code in (200, 202)
    end = time.time() + 30
    while time.time() < end and client.get("/api/analysis").json()["running"]:
        time.sleep(0.05)
    t = tracks(client)
    assert t["01 Sun.mp3"]["analysis"]["status"] == "na" and t["01 Sun.mp3"]["analysis"]["data"] is None
    # the lossless track is analysed (a tiny silent test FLAC may end in "error" on slow runners: what matters
    # here is that it is NOT marked "not applicable" like the lossy ones)
    assert t["01 f.flac"]["analysis"]["status"] in ("done", "error")
    an = album(client, "Pop MP3")["analysis"]
    assert an["na"] == 2 and an["done"] == 0


# ------------------------------------------------------------------ plan: same-format destinations only


def test_plan_mp3_album_only_goes_to_the_mp3_destination(client, lib, settings):
    open_ws(client)
    prof = set_phone(client, settings, "opus")
    pl = plan(client, ("flac", "mp3", "opus", "flac_lite"), [album_id(client, "Pop MP3")], profile=prof)
    assert pl["ok"], pl
    assert {i["destination"] for i in pl["items"]} == {"mp3"} and len(pl["items"]) == 2
    assert all(i["lossy"] and i["path"].endswith(".mp3") for i in pl["items"])
    notes = notes_text(pl)
    assert sum("Sorgente lossy: niente ricodifica" in n for n in notes) == 3  # FLAC, Phone, Reduced FLAC
    assert any("copiato senza ricodifica" in n for n in notes)
    assert not any(c["destination"] != "mp3" for c in pl["covers"])
    info = pl["lossy_albums"][str(album_id(client, "Pop MP3"))]
    assert info["kind"] == "lossy" and info["exported"] == ["mp3"] and sorted(info["skipped"]) == ["flac", "flac_lite", "opus"]


def test_plan_aac_and_opus_only_to_a_matching_phone_codec(client, lib, settings):
    open_ws(client)
    aac, opus = album_id(client, "Pop AAC"), album_id(client, "Pop Opus")
    for codec, ok_album, bad_album in (("aac", aac, opus), ("opus", opus, aac)):
        prof = set_phone(client, settings, codec)
        pl = plan(client, ("mp3", "opus"), [ok_album, bad_album], profile=prof)
        assert {(i["album_id"], i["destination"]) for i in pl["items"]} == {(ok_album, "opus")}
        assert all(i["path"].endswith(".m4a" if codec == "aac" else ".opus") for i in pl["items"])
    prof = set_phone(client, settings, "alac")  # ALAC is a lossless codec: nothing lossy goes there
    pl = plan(client, ("mp3", "opus"), [aac, opus], profile=prof)
    assert pl["items"] == []


def test_plan_vorbis_is_skipped_everywhere(client, lib, settings):
    open_ws(client)
    prof = set_phone(client, settings, "opus")
    pl = plan(client, ("flac", "mp3", "opus", "flac_lite"), [album_id(client, "Pop Vorbis")], profile=prof)
    assert pl["items"] == [] and pl["ok"]
    assert sum("Sorgente lossy: niente ricodifica" in n for n in notes_text(pl)) == 4


def test_plan_mixed_album_follows_the_stricter_rule(client, lib, settings, make_flac):
    d = lib / "Mix" / "Half"
    make_flac(d / "01 a.flac", [("ARTIST", "Mira"), ("ALBUM", "Half"), ("TITLE", "a"), ("TRACKNUMBER", "1")])
    S.make_mp3(d / "02 b.mp3", {"title": "b", "artist": "Mira", "album": "Half", "track": "2"})
    open_ws(client)
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Half")])
    # the FLAC destination would have to re-encode the MP3: skipped for the album; MP3: the FLAC is encoded, the MP3 copied
    assert {i["destination"] for i in pl["items"]} == {"mp3"} and len(pl["items"]) == 2
    assert sorted(i["lossy"] for i in pl["items"]) == [False, True]
    before = hash_tree(settings.source)
    run = run_export(client, pl)
    url = f"/api/export/runs/{run['id']}/cleanup"
    pv = client.get(url).json()
    assert not pv["album_ids"] and pv["blocked"][0]["files"][0].endswith("01 a.flac")
    assert client.post(url, json={"mode": "delete", "confirm_count": 2,
                                  "allow_delete_without_flac": True}).status_code == 400
    assert hash_tree(settings.source) == before


def test_lossless_plan_is_unchanged_by_the_lossy_rules(client, library):
    open_ws(client)
    pl = plan(client, ("flac", "mp3"))
    assert len(pl["items"]) == 22 and pl["lossy_albums"] == {}
    assert not any("Sorgente lossy" in n for n in notes_text(pl))


# ------------------------------------------------------------------ export: bytes untouched, tags rewritten


def set_id3(client, version: str, v1: bool = False) -> None:
    for e in client.get("/api/encoder-profiles").json():
        client.put(f"/api/encoder-profiles/{e['id']}", json={**{k: v for k, v in e.items() if k != "id"}, "id3_version": version, "id3v1": v1})


def test_mp3_export_copies_the_audio_and_rewrites_the_id3(client, lib, settings):
    set_id3(client, "2.3")
    open_ws(client)
    prof = set_phone(client, settings, "opus")
    src = lib / "Amazon" / "Pop MP3" / "01 Sun.mp3"
    # an edit in the overlay reaches the file
    tid = tracks(client)["01 Sun.mp3"]["id"]
    r = client.post("/api/tracks/edit", json={"items": [{"track_id": tid, "ops": [{"op": "set", "key": "TITLE", "values": ["Sun (edited)"]}]}]})
    assert r.status_code == 200, r.text
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Pop MP3")], profile=prof)
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["verified"] >= 2 and run["totals"]["error"] == 0, run
    out = next(settings.export_mp3.rglob("01. Sun*.mp3"))
    assert not list(settings.export_flac.rglob("*"))  # the FLAC destination has nothing for it
    assert client.get(f"/api/export/runs/{run['id']}/cleanup").json()["delete_allowed"]
    s, d = lossy.mp3_payload_bounds(src), lossy.mp3_payload_bounds(out)
    assert lossy.payload_digest(src, "mp3") == lossy.payload_digest(out, "mp3")  # the MPEG frames, byte for byte
    assert src.read_bytes()[s[0]:s[1]] == out.read_bytes()[d[0]:d[1]]
    id3 = ID3(out, translate=False)
    assert tuple(id3.version) == (2, 3, 0) and str(id3["TIT2"]) == "Sun (edited)" and str(id3["TYER"]) == "2023"
    assert "TDRC" not in id3 and id3["APIC:"].data == COVER  # v2.3 date frames, cover kept
    assert out.read_bytes()[-128:-125] != b"TAG"  # no ID3v1 unless the profile asks for it


def test_id3v1_option_and_replaygain_off_strips_the_gain_tags(client, lib, settings):
    set_id3(client, "2.4", v1=True)
    open_ws(client)
    pl = plan(client, ("mp3",), [album_id(client, "Pop MP3")])
    run_export(client, pl)
    out = next(settings.export_mp3.rglob("01. Sun*.mp3"))
    assert out.read_bytes()[-128:-125] == b"TAG"
    gains = [k for k in ID3(out) if k.startswith("TXXX") and "replaygain" in k.lower()]
    assert gains == []  # RG is off in the profile: the source's gain tags are not written
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    body = {"name": "Standard", "flac": prof["flac"], "mp3": {**prof["mp3"], "replaygain": "track"}}
    assert client.put(f"/api/export-profiles/{prof['id']}", json=body).status_code == 200
    pl = plan(client, ("mp3",), [album_id(client, "Pop MP3")])
    run_export(client, pl, conflict="overwrite")
    out = next(settings.export_mp3.rglob("01. Sun*.mp3"))
    assert any(k.lower().startswith("txxx:replaygain_track_gain") for k in ID3(out))  # kept, not measured
    assert strip_gain_tags({"REPLAYGAIN_TRACK_GAIN": ["x"], "R128_TRACK_GAIN": ["1"], "TITLE": ["t"]}) == {"TITLE": ["t"]}


def test_aac_to_phone_aac(client, lib, settings):
    open_ws(client)
    prof = set_phone(client, settings, "aac")
    pl = plan(client, ("flac", "mp3", "opus"), [album_id(client, "Pop AAC")], profile=prof)
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["verified"] == 2 and run["totals"]["error"] == 0, run
    phone = settings.export_flac.parent / "phone"
    out = next(phone.rglob("01. Sun*.m4a"))
    src = lib / "Apple" / "Pop AAC" / "01 Sun.m4a"
    assert lossy.mp4_mdat_digest(src) == lossy.mp4_mdat_digest(out)
    m = MP4(out)
    assert m.tags["\xa9nam"] == ["Sun"] and len(m.tags["covr"]) == 1 and m.info.codec.startswith("mp4a")
    assert not list(settings.export_flac.rglob("*")) and not list(settings.export_mp3.rglob("*"))


def test_opus_to_phone_opus(client, lib, settings):
    open_ws(client)
    prof = set_phone(client, settings, "opus")
    pl = plan(client, ("flac", "mp3", "opus"), [album_id(client, "Pop Opus")], profile=prof)
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["verified"] == 2 and run["totals"]["error"] == 0, run
    phone = settings.export_flac.parent / "phone"
    out = next(phone.rglob("01. Sun*.opus"))
    src = lib / "Bandcamp" / "Pop Opus" / "01 Sun.opus"
    assert lossy.decoded_md5(src) == lossy.decoded_md5(out)
    o = OggOpus(out)
    assert o.tags["TITLE"] == ["Sun"] and len(o.tags["METADATA_BLOCK_PICTURE"]) == 1
    assert not list(settings.export_flac.rglob("*")) and not list(settings.export_mp3.rglob("*"))


def test_ogg_with_opus_inside_goes_to_the_phone_opus_destination(client, settings):
    a = settings.source / "Acquisti" / "Ogg Opus"
    S.make_opus(a / "01 x.ogg", {"TITLE": "x", "ARTIST": "Mira", "ALBUM": "Ogg Opus", "TRACKNUMBER": "1",
                                "R128_TRACK_GAIN": "-512"})
    open_ws(client)
    t = tracks(client)["01 x.ogg"]
    assert t["codec"] == "opus" and t["lossy"] and t["tags"]["R128_TRACK_GAIN"] == ["-512"]
    prof = set_phone(client, settings, "opus", replaygain="track")
    pl = plan(client, ("opus",), None, profile=prof)
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 1, run
    out = next((settings.export_flac.parent / "phone").rglob("*.opus"))
    assert OggOpus(out).tags["R128_TRACK_GAIN"] == ["-512"]  # the source's gain tag kept: nothing is measured
    assert lossy.decoded_md5(out) == lossy.decoded_md5(a / "01 x.ogg")


def test_destination_check_leaves_lossy_tracks_out_of_the_md5_search(client, lib):
    open_ws(client)
    albums = {a["name"]: a for a in client.get("/api/albums").json()}
    dc = albums["Pop MP3"].get("dest_check") or {}
    assert not dc.get("md5_missing")  # no "MD5 missing" note for a file that cannot have one


def test_vorbis_export_writes_nothing(client, lib, settings):
    open_ws(client)
    prof = set_phone(client, settings, "opus")
    pl = plan(client, ("flac", "mp3", "opus"), [album_id(client, "Pop Vorbis")], profile=prof)
    body = {key: pl[key] for key in ("profile_id", "destinations", "album_ids", "token")}
    assert client.post("/api/export/runs", json=body).status_code == 400
    assert client.get("/api/export/runs").json() == []
    assert not list(settings.export_flac.rglob("*")) and not list(settings.export_mp3.rglob("*"))
    assert not list((settings.export_flac.parent / "phone").rglob("*.*"))


def test_source_files_are_not_modified_by_an_export(client, lib, settings):
    open_ws(client)
    before = hash_tree(settings.source)
    prof = set_phone(client, settings, "aac")
    pl = plan(client, ("mp3", "opus"), None, profile=prof)
    run_export(client, pl)
    assert hash_tree(settings.source) == before


# ------------------------------------------------------------------ verification


def test_verification_detects_a_tampered_payload_and_tags(lib, tmp_path):
    src = lib / "Amazon" / "Pop MP3" / "01 Sun.mp3"
    dest = tmp_path / "out.mp3"
    tags = {"TITLE": ["Sun"], "ARTIST": ["Mira"], "DATE": ["2023-05-04"]}
    cover = PreparedImage(COVER, "image/jpeg", 64, 64, 24)
    write_lossy_copy(src, dest, tags, cover, "mp3", id3_version="2.3")
    ok, msg = V.verify_lossy_copy(src, dest, tags, cover, "mp3", id3_version="2.3")
    assert ok and msg is None
    # tags that differ from the intended ones
    ok, msg = V.verify_lossy_copy(src, dest, {**tags, "TITLE": ["Other"]}, cover, "mp3", id3_version="2.3")
    assert not ok
    # a flipped byte in the audio frames
    raw = bytearray(dest.read_bytes())
    start, end = lossy.mp3_payload_bounds(dest)
    raw[(start + end) // 2] ^= 0xFF
    dest.write_bytes(bytes(raw))
    ok, msg = V.verify_lossy_copy(src, dest, tags, cover, "mp3", id3_version="2.3")
    assert not ok and msg["code"] == "verify.payload_differs"


@pytest.mark.parametrize("codec,name", [("aac", "Apple/Pop AAC/01 Sun.m4a"), ("opus", "Bandcamp/Pop Opus/01 Sun.opus")])
def test_verification_of_aac_and_opus_copies(lib, tmp_path, codec, name):
    src = lib / name
    dest = tmp_path / f"out{src.suffix}"
    tags = {"TITLE": ["Sun"], "ALBUM": ["Pop"]}
    write_lossy_copy(src, dest, tags, None, codec)
    ok, msg = V.verify_lossy_copy(src, dest, tags, None, codec)
    assert ok, msg
    assert lossy.payload_digest(src, codec) == lossy.payload_digest(dest, codec)
    other_src = (  # the same container holding different audio
        S.make_opus(tmp_path / "o.opus", seconds=0.9) if codec == "opus" else S.make_m4a(tmp_path / "o.m4a", codec="aac", seconds=0.9)
    )
    other = tmp_path / f"other{src.suffix}"
    write_lossy_copy(other_src, other, tags, None, codec)
    ok, msg = V.verify_lossy_copy(src, other, tags, None, codec)
    assert not ok and msg["code"] == "verify.payload_differs"


def test_mp3_payload_ignores_id3v2_id3v1_and_ape(tmp_path):
    p = S.make_mp3(tmp_path / "a.mp3", {"title": "x"})
    base = lossy.payload_digest(p, "mp3")
    start, end = lossy.mp3_payload_bounds(p)
    frames = p.read_bytes()[start:end]
    footer = b"APETAGEX" + (2000).to_bytes(4, "little") + (40).to_bytes(4, "little") + (1).to_bytes(4, "little")
    footer += (0).to_bytes(4, "little") + bytes(8)  # an APEv2 footer: 8 bytes of items + the 32-byte footer = 40
    q = tmp_path / "b.mp3"
    q.write_bytes(frames + bytes(8) + footer + b"TAG" + bytes(125))
    assert lossy.payload_digest(q, "mp3") == base
    assert lossy.mp3_payload_bounds(q) == (0, len(frames))


# ------------------------------------------------------------------ misc


def test_audio_route_serves_lossy_with_its_mime_type(client, lib):
    open_ws(client)
    tid = tracks(client)["01 Sun.mp3"]["id"]
    r = client.get(f"/api/tracks/{tid}/audio")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"


def test_destination_rules():
    assert lossy.destination_ok("mp3", "mp3") and not lossy.destination_ok("aac", "mp3")
    assert lossy.destination_ok("aac", "opus", "aac") and not lossy.destination_ok("aac", "opus", "opus")
    assert lossy.destination_ok("opus", "opus", "opus") and not lossy.destination_ok("opus", "opus", "alac")
    assert not any(lossy.destination_ok("vorbis", d, c) for d in ("flac", "mp3", "opus", "flac_lite") for c in ("opus", "aac", "alac", None))
    assert not any(lossy.destination_ok(c, d) for c in ("mp3", "aac", "opus") for d in ("flac", "flac_lite"))
