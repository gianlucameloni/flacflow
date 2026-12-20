"""Other lossless and DSD sources converted to FLAC in staging (DESIGN 17.2)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path

import pytest
import srcfmt as S
from conftest import hash_tree, jpeg_bytes, wait_loaded
from mutagen.flac import FLAC
from test_cleanup import do_cleanup, export, open_ws
from test_extras import go, profile, read_manifest
from test_integrity import wait_integrity

from flacflow.core import convert, sources
from flacflow.core.purchases import PurchaseWatcher
from flacflow.core.scan import count_flacs

T1 = {"title": "One", "artist": "Yuki", "album": "Mixed", "track": "1/4"}


def tr(n: int, title: str) -> dict[str, str]:
    return {"title": title, "artist": "Yuki", "album": "Mixed", "track": f"{n}/4", "date": "2021"}


@pytest.fixture
def mixed(settings, make_flac) -> Path:
    """One album with FLAC, WAV (ID3), ALAC (tags + cover) and AIFF files (an AAC M4A is a lossy source: test_lossy.py)."""
    d = settings.source / "Acquisti" / "Mixed"
    make_flac(d / "01 one.flac", [("ARTIST", "Yuki"), ("ALBUM", "Mixed"), ("TITLE", "One"), ("TRACKNUMBER", "1"), ("DATE", "2021")])
    S.make_wav(d / "02 two.wav", tags=tr(2, "Two"))
    S.make_m4a(d / "03 three.m4a", tags=tr(3, "Three"), cover=jpeg_bytes())
    S.make_aiff(d / "04 four.aiff", tags=tr(4, "Four"))
    return d


def tracks(client) -> dict[str, dict]:
    return {t["filename"]: t for t in client.get("/api/tracks").json()["tracks"]}


def pcm_md5(path: Path, fmt: str = "s16le") -> str:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", fmt, "-"],
                         capture_output=True, check=True).stdout
    return hashlib.md5(out).hexdigest()


def staging_files(settings) -> list[Path]:
    d = settings.staging_dir
    return sorted(p for p in d.rglob("*.flac")) if d.is_dir() else []


def staging_dirs(settings) -> list[Path]:
    d = settings.staging_dir
    return sorted(p for p in d.iterdir()) if d.is_dir() else []


# ------------------------------------------------------------------ load, tags, covers


def test_mixed_album_loads_converts_and_leaves_sources_untouched(client, mixed, settings):
    before = hash_tree(settings.source)
    open_ws(client)
    assert hash_tree(settings.source) == before  # the originals are never touched
    ws = client.get("/api/workspace").json()
    assert ws["status"] == "loaded", ws.get("error")
    assert ws["track_count"] == 4 and ws["album_count"] == 1
    assert ws["warnings"] == []
    t = tracks(client)
    assert sorted(t) == ["01 one.flac", "02 two.wav", "03 three.m4a", "04 four.aiff"]  # the original names
    assert [t[n]["src_format"] for n in sorted(t)] == [None, "WAV", "ALAC", "AIFF"]
    assert not any(x["lossy"] for x in t.values())
    assert t["02 two.wav"]["tags"]["TITLE"] == ["Two"]
    assert t["02 two.wav"]["tags"]["TRACKNUMBER"] == ["2"] and t["02 two.wav"]["tags"]["TRACKTOTAL"] == ["4"]
    assert t["03 three.m4a"]["tags"]["ALBUM"] == ["Mixed"] and t["04 four.aiff"]["tags"]["TITLE"] == ["Four"]
    assert len(t["03 three.m4a"]["pictures"]) == 1 and t["03 three.m4a"]["pictures"][0]["mime"] == "image/jpeg"
    assert t["02 two.wav"]["sample_rate"] == 44100 and t["02 two.wav"]["bit_depth"] == 16
    album = client.get("/api/albums").json()[0]
    assert album["name"] == "Mixed" and album["source_formats"] == ["AIFF", "ALAC", "FLAC", "WAV"]
    assert album["source_kind"] == "lossless"
    assert album["converted_from_dsd"] is False
    # three converted FLACs sit in staging; the workspace reads them
    assert len(staging_files(settings)) == 3
    with client.app.state.engine.connect() as c:  # noqa: F841
        pass
    p = sources.resolve_source(settings, "Acquisti/Mixed/02 two.wav")
    assert p.suffix == ".flac" and settings.staging_dir in p.parents


def test_converted_flac_is_bit_identical_to_the_decoded_source(client, settings):
    d = settings.source / "A"
    S.make_wav(d / "a16.wav", tags=T1)
    S.make_wav(d / "b24.wav", rate=96000, codec="pcm_s24le", tags=T1)
    S.make_aiff(d / "c.aiff", codec="pcm_s24be", tags=T1)
    S.make_m4a(d / "d.m4a", tags=T1)
    open_ws(client, "A")
    assert client.get("/api/workspace").json()["track_count"] == 4
    for name, fmt, depth, rate in (("a16.wav", "s16le", 16, 44100), ("b24.wav", "s24le", 24, 96000),
                                   ("c.aiff", "s24le", 24, 44100), ("d.m4a", "s16le", 16, 44100)):
        staged = sources.resolve_source(settings, f"A/{name}")
        info = FLAC(staged).info
        assert (info.bits_per_sample, info.sample_rate) == (depth, rate), name
        assert f"{info.md5_signature:032x}" == pcm_md5(settings.source / "A" / name, fmt), name


def test_riff_info_fallback_for_wav_without_id3(client, settings):
    S.make_wav(settings.source / "I" / "x.wav", tags={"title": "Info Title", "artist": "Info Artist"}, id3=False)
    open_ws(client, "I")
    assert tracks(client)["x.wav"]["tags"] == {"ARTIST": ["Info Artist"], "TITLE": ["Info Title"]}


@pytest.mark.parametrize("artists", [[], ["A", "B"]])
def test_mixed_wav_fills_only_missing_id3_fields(client, settings, artists):
    from mutagen.id3 import APIC, TIT2, TPE1
    from mutagen.wave import WAVE

    path = S.make_wav(settings.source / "Mixed" / "track.wav", id3=False, tags={
        "title": "RIFF title", "artist": "RIFF artist", "album": "RIFF album",
        "date": "2024", "track": "3/12",
    })
    audio = WAVE(path)
    audio.add_tags()
    audio.tags.add(TIT2(encoding=3, text=["Titolo 東京"]))
    if artists:
        audio.tags.add(TPE1(encoding=3, text=artists))
    cover = jpeg_bytes()
    audio.tags.add(APIC(encoding=3, mime="image/jpeg", type=3, data=cover))
    audio.save()
    before = hash_tree(settings.source)
    open_ws(client, "Mixed")
    assert tracks(client)["track.wav"]["tags"] == {
        "TITLE": ["Titolo 東京"], "ARTIST": artists or ["RIFF artist"], "ALBUM": ["RIFF album"],
        "DATE": ["2024"], "TRACKNUMBER": ["3"], "TRACKTOTAL": ["12"],
    }
    staged = FLAC(sources.resolve_source(settings, "Mixed/track.wav"))
    assert [pic.data for pic in staged.pictures] == [cover]
    assert f"{staged.info.md5_signature:032x}" == pcm_md5(path)
    assert hash_tree(settings.source) == before


def test_32bit_and_float_sources_become_24_bit_with_a_note(client, settings):
    d = settings.source / "F"
    S.make_wav(d / "f.wav", codec="pcm_f32le", tags=T1)
    S.make_wav(d / "i.wav", codec="pcm_s32le", tags=T1)
    open_ws(client, "F")
    t = tracks(client)
    assert t["f.wav"]["bit_depth"] == 24 and t["i.wav"]["bit_depth"] == 24
    album = client.get("/api/albums").json(raw=True)[0]
    assert len(album["notes"]) == 1
    note = album["notes"][0]
    assert note["code"] == "summary.note_bit24" and note["params"]["n"] == 2


# ------------------------------------------------------------------ DSD


def test_dsd_rate_auto_and_setting(client, settings):
    d = settings.source / "D"
    S.make_dsf(d / "a64.dsf", id3=True)
    S.make_dsf(d / "b128.dsf", rate=5644800)
    open_ws(client, "D")
    t = tracks(client)
    assert (t["a64.dsf"]["sample_rate"], t["a64.dsf"]["bit_depth"]) == (88200, 24)
    assert t["b128.dsf"]["sample_rate"] == 176400 and t["a64.dsf"]["src_format"] == "DSD64"
    assert t["b128.dsf"]["src_format"] == "DSD128"
    assert t["a64.dsf"]["tags"]["TITLE"] == ["Silence"]
    album = client.get("/api/albums").json(raw=True)[0]
    assert album["converted_from_dsd"] is True and album["source_formats"] == ["DSD128", "DSD64"]
    assert {n["code"] for n in album["notes"]} == {"summary.note_dsd"}
    assert abs(t["a64.dsf"]["duration"] - 0.5) < 0.1
    client.delete("/api/workspace")
    # the setting forces 176.4 kHz for DSD64 too
    assert client.put("/api/settings/general", json={"dsd_rate": "176.4"}).json()["dsd_rate"] == "176.4"
    open_ws(client, "D")
    assert tracks(client)["a64.dsf"]["sample_rate"] == 176400
    client.delete("/api/workspace")
    assert client.put("/api/settings/general", json={"dsd_rate": "88.2"}).status_code == 200
    open_ws(client, "D")
    assert tracks(client)["b128.dsf"]["sample_rate"] == 88200


def test_dsd_rate_setting_validation_and_backup(client):
    assert client.get("/api/settings/general").json()["dsd_rate"] == "auto"
    assert client.put("/api/settings/general", json={"dsd_rate": "44.1"}).status_code == 400
    client.put("/api/settings/general", json={"dsd_rate": "176.4"})
    doc = client.get("/api/settings/file").json()
    assert doc["general"]["dsd_rate"] == "176.4"


def test_dsd_duration_mismatch_is_an_error(settings, tmp_path):
    p = convert.probe(S.make_dsf(tmp_path / "x.dsf"))
    p.duration = 5.0  # the source claims much more than what decodes
    with pytest.raises(convert.ConvertError):
        convert.convert_file(p, tmp_path / "o" / "x.flac", lambda: False)
    assert not (tmp_path / "o" / "x.flac").exists()


def test_md5_mismatch_is_an_error_and_track_not_loaded(client, settings, monkeypatch):
    S.make_wav(settings.source / "M" / "a.wav", tags=T1)
    S.make_wav(settings.source / "M" / "b.wav", tags=T1, freq=880)
    real = convert.source_md5
    calls = {"n": 0}

    def flaky(path):  # noqa: ANN001, ANN202
        calls["n"] += 1
        return 12345 if str(path).endswith("a.wav.flac.part") else real(path)

    monkeypatch.setattr(convert, "source_md5", flaky)
    open_ws(client, "M")
    ws = client.get("/api/workspace").json()
    assert ws["track_count"] == 1 and "a.wav" in json.dumps(ws["warnings"]) and "MD5" in json.dumps(ws["warnings"])
    assert sorted(tracks(client)) == ["b.wav"]


# ------------------------------------------------------------------ integrity


def test_integrity_checks_the_flac_and_the_original(client, settings):
    d = settings.source / "G"
    S.make_wav(d / "a.wav", tags=T1)
    S.make_m4a(d / "b.m4a", tags=T1)
    open_ws(client, "G")
    wait_integrity(client)
    t = tracks(client)
    assert t["a.wav"]["integrity"]["status"] == "ok" and t["b.m4a"]["integrity"]["status"] == "ok"
    # the original becomes unreadable while the staged FLAC stays fine
    (d / "b.m4a").write_bytes((d / "b.m4a").read_bytes()[:100])
    assert client.post("/api/integrity/check", json={"all": True, "force": True}).status_code in (200, 202)
    wait_integrity(client)
    t = tracks(client)
    assert t["b.m4a"]["integrity"]["status"] == "corrupt"
    assert "originale" in json.dumps(t["b.m4a"]["integrity"]["message"], ensure_ascii=False)
    assert t["a.wav"]["integrity"]["status"] == "ok"


# ------------------------------------------------------------------ export and manifest


def test_export_of_converted_album_and_manifest_fields(client, mixed, settings):
    open_ws(client)
    prof = profile(client, manifest=True)
    pl, run = go(client, prof, names=["Mixed"])
    out = sorted(settings.export_flac.rglob("*.flac"))
    assert len(out) == 4
    folder = out[0].parent
    wav_out = next(p for p in out if "Two" in p.name)
    assert FLAC(wav_out).tags["TITLE"] == ["Two"]
    assert f"{FLAC(wav_out).info.md5_signature:032x}" == pcm_md5(settings.source / "Acquisti/Mixed/02 two.wav")
    doc = read_manifest(folder / "flacflow.json")
    assert doc["source"]["format"] == ["AIFF", "ALAC", "FLAC", "WAV"]
    assert doc["source"]["conversion"] == ["pcm→flac"]
    assert "dsd_rate_hz" not in doc["source"]


def test_manifest_records_dsd(client, settings):
    S.make_dsf(settings.source / "Acquisti" / "Dsd" / "01.dsf", id3=True)
    open_ws(client)
    prof = profile(client, manifest=True)
    go(client, prof)
    doc = read_manifest(next(settings.export_flac.rglob("flacflow.json")))
    assert doc["source"]["format"] == ["DSD64"] and doc["source"]["conversion"] == ["dsd→pcm"]
    assert doc["source"]["dsd_rate_hz"] == [88200]


def test_plain_flac_manifest_unchanged(client, library, settings):
    open_ws(client)
    go(client, profile(client, manifest=True), names=["Blue"])
    doc = read_manifest(settings.export_flac / "Rina" / "Blue" / "flacflow.json")
    assert doc["source"] == {"kind": "folder", "path": "Acquisti/Nested/Rina/Blue"}


# ------------------------------------------------------------------ cleanup


def wav_album(settings, name="W", n=2) -> Path:
    d = settings.source / "Acquisti" / name
    for i in range(1, n + 1):
        S.make_wav(d / f"{i:02d}.wav", tags={"title": f"T{i}", "artist": "Yuki", "album": name, "track": f"{i}/{n}"})
    (d / "cover.jpg").write_bytes(jpeg_bytes())
    return d


def test_cleanup_keep_leaves_originals_and_drops_staging(client, settings):
    d = wav_album(settings)
    other = wav_album(settings, "Other")
    before = hash_tree(settings.source)
    open_ws(client)
    assert len(staging_files(settings)) == 4
    run = export(client, ["W"])
    r = do_cleanup(client, run, "keep")
    assert r.status_code == 200 and r.json()["workspace_closed"] is False
    assert hash_tree(settings.source) == before
    assert len(staging_files(settings)) == 2 and not any("W/" in str(p) for p in staging_files(settings))
    run2 = export(client, ["Other"])
    assert do_cleanup(client, run2, "keep").json()["workspace_closed"] is True
    assert staging_dirs(settings) == []
    assert d.is_dir() and other.is_dir()


@pytest.mark.parametrize("before_export", [True, False])
def test_changed_original_blocks_delete(client, settings, before_export):
    d = wav_album(settings)
    open_ws(client)
    if not before_export:
        run = export(client, ["W"])
    original = d / "01.wav"
    data = original.read_bytes()
    original.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    if before_export:
        run = export(client, ["W"])
    before = hash_tree(settings.source)
    assert do_cleanup(client, run, "delete", 3).status_code == 400
    assert hash_tree(settings.source) == before


def test_cleanup_delete_removes_the_originals(client, settings):
    d = wav_album(settings)
    keep = wav_album(settings, "Other")
    open_ws(client)
    run = export(client, ["W"])
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == ["Acquisti/W"] and pv["file_count"] == 3  # 2 WAV + the cover
    r = do_cleanup(client, run, "delete", 3)
    assert r.status_code == 200, r.text
    assert not d.exists() and keep.is_dir()
    assert not any("W" in p.name.split(".")[0] and "Other" not in str(p) for p in staging_files(settings))
    assert len(staging_files(settings)) == 2


def test_cleanup_archive_moves_the_original_folder(client, settings, tmp_path):
    d = wav_album(settings)
    wav_album(settings, "Other")
    arch = settings.source.parent / "archive"
    arch.mkdir()
    object.__setattr__(settings, "archive_roots", str(arch))
    assert client.put("/api/settings/general", json={"archive_dir": str(arch / "done")}).status_code == 200
    open_ws(client)
    run = export(client, ["W"])
    r = do_cleanup(client, run, "archive")
    assert r.status_code == 200, r.text
    assert not d.exists(), r.json()
    moved = arch / "done" / "Acquisti" / "W"  # the path from the source root is kept (DESIGN 18.6)
    assert sorted(p.name for p in moved.iterdir()) == ["01.wav", "02.wav", "cover.jpg"]
    assert not any(p.suffix == ".flac" for p in moved.rglob("*"))  # no staging copy travels along
    assert len(staging_files(settings)) == 2


def test_unexported_source_file_keeps_the_folder(client, settings):
    """The 'whole folder' rule counts every source format: a WAV that was not loaded keeps it."""
    d = wav_album(settings)
    (d / "03.dsf").write_bytes(b"not really a dsd file")  # fails to convert, so it is not a track
    open_ws(client)
    assert client.get("/api/workspace").json()["track_count"] == 2
    run = export(client, ["W"])
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["whole_folders"] == [] and sorted(pv["files"]) == ["Acquisti/W/01.wav", "Acquisti/W/02.wav"]
    assert pv["left"] == ["Acquisti/W/03.dsf"]


# ------------------------------------------------------------------ poller


def test_poller_counts_wav_and_aac_purchases(client, settings):
    src = settings.source
    S.make_wav(src / "Wav Album" / "01.wav")
    S.make_m4a(src / "Lossy" / "01.m4a", codec="aac")
    S.make_m4a(src / "Alac" / "01.m4a")
    S.make_dsf(src / "Dsd" / "01.dsf")
    w = PurchaseWatcher(settings=settings, engine=client.app.state.engine, bus=client.app.state.bus, settle_seconds=0)
    client.app.state.purchases.stop()
    client.app.state.purchases = w
    items = client.post("/api/purchases/check").json()["items"]
    assert sorted(i["path"] for i in items) == ["Alac", "Dsd", "Lossy", "Wav Album"]
    assert count_flacs(src)[0] == 4
    br = client.get("/api/browse", params={"path": ""}).json()
    assert {e["name"]: e["flac_count"] for e in br["entries"]}["Lossy"] == 1


# ------------------------------------------------------------------ cancel and space


def test_cancel_during_conversion_cleans_staging(client, settings, monkeypatch):
    wav_album(settings)
    started = threading.Event()

    def slow(p, dest, cancelled, registry=None):  # noqa: ANN001, ANN202
        started.set()
        while not cancelled():
            time.sleep(0.02)
        raise convert.ConvertCancelled

    monkeypatch.setattr(convert, "convert_file", slow)
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    assert started.wait(10)
    ws = client.get("/api/workspace").json()
    assert ws["status"] == "loading" and ws["progress"]["stage"] == "converting"
    assert client.delete("/api/workspace").status_code == 204
    assert client.get("/api/workspace").json()["status"] == "empty"
    assert staging_dirs(settings) == []


def test_not_enough_space_is_a_clear_error(client, settings, monkeypatch):
    wav_album(settings)
    monkeypatch.setattr(convert, "free_space", lambda _p: 1024)
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    ws = wait_loaded(client)
    assert ws["status"] == "error" and "Spazio insufficiente" in json.dumps(ws["error"], ensure_ascii=False)
    assert staging_dirs(settings) == []
    assert client.delete("/api/workspace").status_code == 204


def test_only_flac_workspace_has_no_staging(client, library, settings):
    open_ws(client)
    assert staging_dirs(settings) == []
    assert all(t["src_format"] is None for t in tracks(client).values())
    a = client.get("/api/albums").json()[0]
    assert a["source_formats"] == ["FLAC"] and a["notes"] == []


def test_restart_recovers_converted_mapping(client, settings):
    wav_album(settings)
    open_ws(client)
    sources.unregister()
    with pytest.raises(Exception):  # noqa: B017 - not registered: the original is not a FLAC at all
        FLAC(sources.resolve_source(settings, "Acquisti/W/01.wav"))
    client.app.state.manager.recover()
    assert sources.resolve_source(settings, "Acquisti/W/01.wav").suffix == ".flac"
