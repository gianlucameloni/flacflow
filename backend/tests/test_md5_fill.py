"""Missing STREAMINFO MD5 (typical of Qobuz): the FLAC export computes it with a lossless re-encode."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import synth
from conftest import jpeg_bytes, txt
from mutagen.flac import FLAC
from test_cleanup import album_id, open_ws
from test_export import plan, run_export, std_profile
from test_export_opus_aac_playlists import unique_flac
from test_integrity import wait_integrity, zero_md5
from test_provider_detection_automatic_mode import (  # noqa: F401
    aclient,
    aset,
    bandcamp_album,
    enable,
    flacs,
    submit,
    wait_outcome,
)
from test_session_destination_folder_checks import album_row, wait_check

from flacflow.core.export import flac_writer
from flacflow.core.export.flac_writer import Md5FillError, PictureSpec, decoded_pcm_md5, write_flac
from flacflow.core.export.images import CoverOptions

TAGS = {"ARTIST": ["Zed"], "ALBUM": ["Zero"], "TITLE": ["One"], "TRACKNUMBER": ["1"]}
SRC_COVER = CoverOptions("source")


def zero_flac(path: Path, bits: int, sr: int = 44100) -> int:
    """A FLAC of ``bits`` bit with its MD5 blanked; returns the real MD5."""
    synth.write_flac(path, synth.normalize(synth.music_like(sr, 1.0)), sr, bits=bits)
    real = int(FLAC(path).info.md5_signature)
    assert real
    zero_md5(path)
    assert FLAC(path).info.md5_signature == 0
    return real


def pictures() -> list[PictureSpec]:
    return [PictureSpec(jpeg_bytes(), "image/jpeg", 3, "front")]


def ffmpeg_pcm_md5(path: Path, bits: int) -> int:
    import hashlib

    fmt = {16: "s16le", 24: "s32le"}[bits]
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-f", fmt, "-"],
                         capture_output=True, check=True).stdout
    if bits == 24:  # ffmpeg widens 24 bit to 32: keep the 3 significant bytes of each sample
        out = b"".join(out[i + 1:i + 4] for i in range(0, len(out), 4))
    return int(hashlib.md5(out).hexdigest(), 16)  # noqa: S324


# ------------------------------------------------------------------ the writer


@pytest.mark.parametrize("bits", [16, 24])
def test_fill_md5_gives_the_real_md5_and_keeps_audio_tags_pictures(tmp_path, bits):
    src = tmp_path / "src.flac"
    real = zero_flac(src, bits)
    seen: list[int] = []
    dest = tmp_path / "out" / "a.flac"
    write_flac(src, dest, TAGS, pictures(), SRC_COVER, fill_md5=True, on_filled=seen.append)
    info = FLAC(dest).info
    assert seen == [real] and int(info.md5_signature) == real
    assert (info.bits_per_sample, info.sample_rate, info.channels) == (bits, 44100, 2)
    # the MD5 equals the PCM MD5 computed independently of the flac CLI's own hash
    assert decoded_pcm_md5(dest) == real == ffmpeg_pcm_md5(dest, bits) == ffmpeg_pcm_md5(src, bits)
    assert subprocess.run(["flac", "--test", "--silent", str(dest)]).returncode == 0
    f = FLAC(dest)
    assert {k.upper(): list(v) for k, v in f.tags.items()} == TAGS
    assert len(f.pictures) == 1 and f.pictures[0].desc == "front"
    assert not list((tmp_path / "out").glob(".fftmp-*"))


def test_fill_md5_off_is_a_passthrough(tmp_path):
    src = tmp_path / "src.flac"
    zero_flac(src, 16)
    dest = tmp_path / "a.flac"
    seen: list[int] = []
    write_flac(src, dest, TAGS, [], SRC_COVER, fill_md5=False, on_filled=seen.append)
    assert seen == [] and FLAC(dest).info.md5_signature == 0
    assert decoded_pcm_md5(dest) == decoded_pcm_md5(src)


def test_a_source_that_has_its_md5_is_copied_not_re_encoded(tmp_path):
    src = tmp_path / "src.flac"
    synth.write_flac(src, synth.normalize(synth.music_like(44100, 1.0)), 44100, bits=16)
    seen: list[int] = []
    dest = tmp_path / "a.flac"
    write_flac(src, dest, TAGS, [], SRC_COVER, fill_md5=True, on_filled=seen.append)
    assert seen == [] and FLAC(dest).info.md5_signature == FLAC(src).info.md5_signature


def test_pcm_mismatch_fails_and_publishes_nothing(tmp_path, monkeypatch):
    src = tmp_path / "src.flac"
    zero_flac(src, 16)
    out = tmp_path / "out"
    dest = out / "a.flac"
    monkeypatch.setattr(flac_writer, "decoded_pcm_md5", lambda *a, **k: 12345)  # never the real one
    with pytest.raises(Md5FillError):
        write_flac(src, dest, TAGS, [], SRC_COVER, fill_md5=True)
    assert not dest.exists() and not list(out.glob("*"))  # no file, no leftover temp file


# ------------------------------------------------------------------ plan, export, verification


@pytest.fixture
def zero_library(client, library):
    for p in sorted((library / "Qobuz/Live").rglob("*.flac")):
        zero_md5(p)
    return library


def flac_md5s(root: Path) -> list[int]:
    return [int(FLAC(p).info.md5_signature) for p in sorted(root.rglob("*.flac"))]


def test_plan_has_an_info_note_and_no_warning(client, zero_library):
    open_ws(client)
    wait_integrity(client)
    pl = plan(client, ("flac",))
    assert pl["ok"] and pl["errors"] == []
    assert [txt(n) for n in pl["notes"]] == ["6 tracce senza MD5 nello STREAMINFO: verrà calcolato nell'export FLAC (ricodifica lossless)."]
    assert not any("MD5" in txt(w) or "verificabil" in txt(w) for w in pl["warnings"])
    # the integrity status of the source stays "unverifiable"
    assert sum(1 for i in pl["items"] if i["integrity"] == "unverifiable") == 6


def test_export_fills_md5_and_verifies(client, zero_library, settings):
    open_ws(client)
    wait_integrity(client)
    run = run_export(client, plan(client, ("flac",)))
    assert run["status"] == "done" and run["totals"]["error"] == 0 and run["totals"]["verify_failed"] == 0
    assert run["md5_filled"] == 6
    live = sorted((settings.export_flac / "Quartet/Live").rglob("*.flac"))
    assert len(live) == 6 and all(int(FLAC(p).info.md5_signature) for p in live)
    for p in live:
        assert decoded_pcm_md5(p) == int(FLAC(p).info.md5_signature)
    rows = client.get(f"/api/export/runs/{run['id']}/items?limit=100").json()["items"]
    assert sum(1 for r in rows if r["message"] and "MD5" in txt(r["message"])) == 6
    assert all(r["status"] == "verified" for r in rows)
    # the sources are untouched
    assert all(FLAC(p).info.md5_signature == 0 for p in (zero_library / "Qobuz/Live").rglob("*.flac"))


def test_export_with_fill_off_keeps_the_zero_md5(client, zero_library, settings):
    open_ws(client)
    wait_integrity(client)
    p = std_profile(client)
    off = client.post("/api/export-profiles", json={**p, "name": "NoFill", "flac": {**p["flac"], "fill_md5": False}}).json()
    assert off["flac"]["fill_md5"] is False
    pl = plan(client, ("flac",), profile=off)
    assert [txt(n) for n in pl["notes"]] == ["6 tracce senza MD5 nello STREAMINFO: non verificabili."]
    assert not any("verificabil" in txt(w) for w in pl["warnings"])
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["error"] == 0 and run["md5_filled"] == 0
    assert flac_md5s(settings.export_flac / "Quartet/Live") == [0] * 6


def test_a_mismatch_fails_the_item_and_publishes_nothing(client, zero_library, settings, monkeypatch):
    open_ws(client)
    wait_integrity(client)
    monkeypatch.setattr(flac_writer, "decoded_pcm_md5", lambda *a, **k: 1)
    pl = plan(client, ("flac",), [album_id(client, "Live")])
    run = run_export(client, pl)
    assert run["totals"]["error"] == 6 and run["md5_filled"] == 0
    assert not list(settings.export_flac.rglob("*.flac")) and not list(settings.export_flac.rglob(".fftmp-*"))
    first = run["errors"][0]
    assert "non è identico" in txt(first["message"])


def test_settings_round_trip_of_fill_md5(client):
    p = std_profile(client)
    assert p["flac"]["fill_md5"] is True and p["flac_lite"]["fill_md5"] is True  # on by default
    body = {"name": p["name"], "flac": {**p["flac"], "fill_md5": False}, "mp3": p["mp3"],
            "flac_lite": {**p["flac_lite"], "fill_md5": False}}
    r = client.put(f"/api/export-profiles/{p['id']}", json=body)
    assert r.status_code == 200
    again = next(x for x in client.get("/api/export-profiles").json() if x["id"] == p["id"])
    assert again["flac"]["fill_md5"] is False and again["flac_lite"]["fill_md5"] is False
    # a profile saved before the option existed (no key in its JSON) reads as on
    from flacflow.core.export.profiles import FlacConfig, FlacLiteConfig

    assert FlacConfig(**{k: v for k, v in p["flac"].items() if k != "fill_md5"}).fill_md5 is True
    assert FlacLiteConfig().fill_md5 is True


def test_flac_lite_passthrough_fills_md5_too(tmp_path):
    from flacflow.core.export.flac_lite import write_flac_lite
    from flacflow.core.export.profiles import FlacLiteConfig

    src = tmp_path / "src.flac"
    real = zero_flac(src, 16)  # 44.1 kHz / 16 bit: within the limits, so it passes through
    seen: list[int] = []
    out = tmp_path / "on.flac"
    d = write_flac_lite(src, out, TAGS, [], SRC_COVER, FlacLiteConfig(), 44100, 16, on_filled=seen.append)
    assert not d.convert and seen == [real] and int(FLAC(out).info.md5_signature) == real
    off = tmp_path / "off.flac"
    write_flac_lite(src, off, TAGS, [], SRC_COVER, FlacLiteConfig(fill_md5=False), 44100, 16)
    assert FLAC(off).info.md5_signature == 0


# ------------------------------------------------------------------ duplicates (destination check)


def test_dest_check_says_the_search_is_not_possible_without_md5(client, settings):
    src = settings.source
    for folder, album, base in (("Shop1/A", "A", 300), ("Shop2/B", "B", 700)):
        for i in range(1, 3):
            unique_flac(src / folder / f"{i:02d} t.flac", base + i * 50,
                        [("ARTIST", "Dup"), ("ALBUM", album), ("TITLE", f"t{i}"), ("TRACKNUMBER", str(i))])
    for p in (src / "Shop2").rglob("*.flac"):
        zero_md5(p)
    open_ws(client, "Shop1")
    run_export(client, plan(client, ("flac",)))
    client.delete("/api/workspace")
    open_ws(client, "Shop2")
    wait_check(client)
    assert album_row(client, "B")["dest_check"] is None  # no badge on the album list
    chk = client.get("/api/destination-check").json()["albums"][str(album_id(client, "B"))]
    assert chk["duplicates"] == [] and chk["md5_missing"] == 2 == chk["md5_total"]
    client.post("/api/destination-check", json={"profile_id": std_profile(client)["id"], "destinations": ["flac"]})
    wait_check(client)
    pl = plan(client, ("flac",))
    assert any("ricerca doppioni non possibile" in txt(n) for n in pl["notes"])
    assert not any("doppion" in txt(w) for w in pl["warnings"])


# ------------------------------------------------------------------ automatic mode


def test_automatic_mode_no_longer_stops_for_a_missing_md5(aclient, aset, make_flac):  # noqa: F811
    enable(aclient)
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    for p in flacs(src):
        zero_md5(p)
    submit(aclient, "Acquisti/Glass - Tidal")
    o = wait_outcome(aclient, "Acquisti/Glass - Tidal")
    assert o["status"] == "done", o
    outs = flacs(aset.export_flac)
    assert len(outs) == 2 and all(int(FLAC(p).info.md5_signature) for p in outs)


def test_automatic_mode_still_stops_on_a_real_warning(aclient, aset, make_flac):  # noqa: F811
    enable(aclient)
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal", DATE=1)  # DATE missing
    for p in flacs(src):
        zero_md5(p)
    submit(aclient, "Acquisti/Glass - Tidal")
    o = wait_outcome(aclient, "Acquisti/Glass - Tidal")
    assert o["status"] == "needs_attention" and flacs(aset.export_flac) == []
