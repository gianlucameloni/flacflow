"""Phase 14: audio MD5 of the sources, Opus/AAC destination and playlists (13.11)."""

from __future__ import annotations

import base64
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import jpeg_bytes, txt
from fastapi.testclient import TestClient
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from sqlmodel import Session, select
from test_cleanup import album_id, open_ws
from test_export import plan, run_export

from flacflow.core.export import lossy_encoder
from flacflow.core.export.profiles import OpusConfig
from flacflow.db.models import HistoryFile, Track

needs_opus = pytest.mark.skipif(lossy_encoder.encoder_missing("opus") is not None, reason="ffmpeg senza libopus")
needs_aac = pytest.mark.skipif(lossy_encoder.encoder_missing("aac") is not None, reason="ffmpeg senza aac")

# ------------------------------------------------------------------ helpers


def put_profile(client: TestClient, name: str = "Standard", **over: dict) -> dict:
    """Save options over the seeded profile (extra files off) and return it."""
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    body = {
        "name": name,
        "flac": {**prof["flac"], "extra_files": False, **over.get("flac", {})},
        "mp3": {**prof["mp3"], **over.get("mp3", {})},
        "opus": {**prof["opus"], **over.get("opus", {})},
    }
    if not body["opus"]["base_path"]:  # the stock test roots leave the phone without a default folder
        body["opus"]["base_path"] = body["mp3"]["base_path"]
    if name == "Standard":
        r = client.put(f"/api/export-profiles/{prof['id']}", json=body)
    else:
        r = client.post("/api/export-profiles", json=body)
    assert r.status_code in (200, 201), r.text
    return r.json()


def unique_flac(path: Path, freq: int, tags: list[tuple[str, str]], cover: bytes | None = None,
                rate: int = 44100, dur: float = 0.4) -> Path:
    """A short FLAC with its own audio (a distinct MD5), unlike the shared ``make_flac`` base."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         f"sine=frequency={freq}:duration={dur}:sample_rate={rate}", "-ac", "2", "-c:a", "flac", str(path)],
        check=True,
    )
    f = FLAC(path)
    f.add_tags() if f.tags is None else None
    for k, v in tags:
        f.tags.append((k, v))
    if cover:
        p = Picture()
        p.type, p.mime, p.data, p.width, p.height, p.depth = 3, "image/jpeg", cover, 64, 64, 24
        f.add_picture(p)
    f.save()
    return path


def hist_rows(client: TestClient) -> list[HistoryFile]:
    with Session(client.app.state.engine) as s:
        return list(s.exec(select(HistoryFile).order_by(HistoryFile.id)).all())


def wait_audit(client: TestClient, timeout: float = 30) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        st = client.get("/api/export-history/audit").json()
        if not st["running"]:
            return st
        time.sleep(0.05)
    raise TimeoutError("audit did not finish")


def export_albums(client: TestClient, names: list[str], dests=("flac", "mp3"), profile=None, **extra):
    ids = [album_id(client, n) for n in names]
    pl = plan(client, dests, ids, profile=profile)
    assert pl["ok"], pl
    return pl, run_export(client, pl, **extra)


def _open(client, rel: str) -> None:
    assert client.post("/api/workspace/open", json={"path": rel}).status_code == 202
    from conftest import wait_loaded

    wait_loaded(client)


def test_track_md5_is_stored_at_load(client, library):
    open_ws(client)
    with Session(client.app.state.engine) as s:
        assert all(t.audio_md5 for t in s.exec(select(Track)).all())


# ------------------------------------------------------------------ Opus / AAC destination (13.11)


def test_profile_defaults_and_validation(client):
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    o = prof["opus"]
    assert o["enabled"] is False and o["codec"] == "opus" and o["mode"] == "vbr" and o["bitrate"] == 160
    assert o["playlist"] is False and o["base_path"] == ""  # no sibling folder with the stock roots: the user chooses
    aac = OpusConfig(codec="aac")
    assert (aac.mode, aac.bitrate, aac.ext, aac.label) == ("cbr", 256, "m4a", "AAC")
    assert OpusConfig().ext == "opus"
    body = {"name": "x", "flac": prof["flac"], "mp3": prof["mp3"], "opus": {**o, "bitrate": 9999}}
    assert client.put(f"/api/export-profiles/{prof['id']}", json=body).status_code == 422
    out_of_roots = {**o, "base_path": "/etc"}
    assert client.put(
        f"/api/export-profiles/{prof['id']}", json={**body, "opus": out_of_roots}
    ).status_code == 400
    assert "opus" in client.get("/api/settings/export").json()["default_bases"]


def test_migration_0016_adds_opus_disabled(tmp_path):
    from alembic import command
    from sqlalchemy import text

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0015")
        conn.execute(text("INSERT INTO exportprofile (name, position, flac, mp3) VALUES ('Old', 0, '{}', '{}')"))
    run_migrations(engine)
    with Session(engine) as s:
        from flacflow.db.models import ExportProfile

        p = s.exec(select(ExportProfile)).one()
        assert p.opus == {}
        assert OpusConfig(**p.opus).enabled is False


@needs_opus
def test_opus_export_tags_cover_and_verification(client, library, settings):
    open_ws(client)
    prof = put_profile(client, opus={"enabled": True, "base_path": str(settings.export_mp3)})
    pl = plan(client, ("opus",), [album_id(client, "Night")], profile=prof)
    assert pl["ok"] and pl["labels"] == {"opus": "Telefono (Opus)"}
    assert {i["path"].rsplit(".", 1)[1] for i in pl["items"]} == {"opus"}
    run = run_export(client, pl)
    assert run["labels"] == {"opus": "Telefono (Opus)"}
    assert run["totals"]["verified"] == run["totals"]["total"] == 4 and run["totals"]["error"] == 0
    path = settings.export_mp3 / "Yuki" / "Night" / "Disc 1" / "01. T11.opus"
    o = OggOpus(path)
    t = {k.upper(): v for k, v in o.tags.items()} if hasattr(o.tags, "items") else {}
    assert t["TITLE"] == ["T11"] and t["ARTIST"] == ["Yuki"] and t["TRACKNUMBER"] == ["1/2"]
    pic = Picture(base64.b64decode(t["METADATA_BLOCK_PICTURE"][0]))
    assert pic.type == 3 and pic.mime == "image/jpeg" and pic.data == jpeg_bytes()
    assert o.info.channels == 2 and abs(o.info.length - 0.3) < 0.1
    assert not any(k.upper().startswith(("REPLAYGAIN", "R128")) for k in t)
    with Session(client.app.state.engine) as s:
        h = s.exec(select(HistoryFile).where(HistoryFile.destination == "opus", HistoryFile.kind == "track")).first()
        assert h.status == "verified" and h.src_md5 and h.sha256
    assert not [p for p in settings.export_mp3.rglob("*") if p.name.startswith(".fftmp")]


@needs_opus
def test_opus_verification_fails_on_damage(client, library, settings, monkeypatch):
    open_ws(client)
    prof = put_profile(client, opus={"enabled": True})
    # a file that decodes with errors / has other tags must fail verification
    real = lossy_encoder.write_opus_tags

    def broken(path, tags, cover):
        real(path, {**tags, "TITLE": ["wrong"]}, cover)

    monkeypatch.setattr(lossy_encoder, "write_opus_tags", broken)
    pl = plan(client, ("opus",), [album_id(client, "Blue")], profile=prof)
    run = run_export(client, pl)
    assert run["totals"]["verify_failed"] == 1
    assert "Tag riletti diversi" in run["errors"][0]["message"]
    assert not [h for h in hist_rows(client) if h.destination == "opus"]  # not recorded


@needs_aac
def test_aac_export_tags_cover_and_verification(client, library, settings):
    open_ws(client)
    prof = put_profile(client, opus={"enabled": True, "codec": "aac", "base_path": str(settings.export_mp3)})
    assert prof["opus"]["bitrate"] == 256 or prof["opus"]["bitrate"] == 160
    pl = plan(client, ("opus",), [album_id(client, "Night")], profile=prof)
    assert pl["ok"] and pl["labels"] == {"opus": "Telefono (AAC)"}
    assert {i["path"].rsplit(".", 1)[1] for i in pl["items"]} == {"m4a"}
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 4 and run["labels"] == {"opus": "Telefono (AAC)"}
    m = MP4(settings.export_mp3 / "Yuki" / "Night" / "Disc 2" / "02. T22.m4a")
    assert m["\xa9nam"] == ["T22"] and m["\xa9ART"] == ["Yuki"] and m["\xa9alb"] == ["Night"]
    assert m["trkn"] == [(2, 2)] and m["disk"] == [(2, 0)]
    assert bytes(m["covr"][0]) == jpeg_bytes()
    assert m.info.sample_rate == 44100 and m.info.channels == 2
    with Session(client.app.state.engine) as s:
        h = s.exec(select(HistoryFile).where(HistoryFile.destination == "opus", HistoryFile.kind == "track")).first()
        assert h.dest_path.endswith(".m4a")
    runs = client.get("/api/export-history").json()["runs"]
    assert runs[0]["counts"]["opus"]["label"] == "Telefono (AAC)"


@needs_aac
def test_aac_vbr_and_custom_tags(client, library, settings):
    open_ws(client)
    prof = put_profile(client, opus={"enabled": True, "codec": "aac", "mode": "vbr", "aac_quality": 1.5})
    ids = [t["id"] for t in client.get(f"/api/albums/{album_id(client, 'Blue')}/tracks").json()["tracks"]]
    r = client.patch("/api/tracks/tags", json={"track_ids": ids, "ops": [
        {"op": "set", "key": "DATE", "values": ["2021-03-04"]},
        {"op": "set", "key": "ALBUMARTIST", "values": ["Rina"]},
        {"op": "set", "key": "ISRC", "values": ["JPXX00000001"]},
        {"op": "set", "key": "MOOD", "values": ["calm", "warm"]},
    ]})
    assert r.status_code == 200, r.text
    run = run_export(client, plan(client, ("opus",), [album_id(client, "Blue")], profile=prof))
    assert run["totals"]["verified"] == 1, [e["message"] for e in run["errors"]]
    p = next(settings.export_mp3.rglob("*.m4a"))
    m = MP4(p)
    assert m["\xa9day"] == ["2021-03-04"] and m["aART"] == ["Rina"]
    assert [bytes(v) for v in m["----:com.apple.iTunes:ISRC"]] == [b"JPXX00000001"]
    assert [bytes(v) for v in m["----:com.apple.iTunes:MOOD"]] == [b"calm", b"warm"]
    assert m.info.bitrate < 200000  # VBR at q 1.5 on a sine: far below the 256 kbps CBR default


@needs_opus
def test_replaygain_is_r128_for_opus_and_itunes_for_aac(client, settings):
    for i in (1, 2):  # long enough for the loudness gating (400 ms blocks)
        unique_flac(settings.source / "Acquisti" / "Loud" / f"{i:02d} l.flac", 300 + 90 * i,
                    [("ARTIST", "Lou"), ("ALBUM", "Loud"), ("TITLE", f"l{i}"), ("TRACKNUMBER", str(i))], dur=2.0)
    _open(client, "Acquisti")
    prof = put_profile(
        client,
        flac={"replaygain": "track"},
        opus={"enabled": True, "replaygain": "album", "base_path": str(settings.export_mp3)},
    )
    loud = album_id(client, "Loud")
    run = run_export(client, plan(client, ("flac", "opus"), [loud], profile=prof))
    assert run["totals"]["verified"] == run["totals"]["total"] == 4 and run["totals"]["error"] == 0
    assert run["replaygain"] and not run["replaygain"]["warnings"], run["replaygain"]
    fl = FLAC(settings.export_flac / "Lou" / "Loud" / "01. l1.flac")
    rg = float(fl["REPLAYGAIN_TRACK_GAIN"][0].split()[0])
    o = OggOpus(settings.export_mp3 / "Lou" / "Loud" / "01. l1.opus")
    tags = {k.upper(): v for k, v in o.tags.items()}
    assert int(tags["R128_TRACK_GAIN"][0]) == pytest.approx(round((rg - 5) * 256), abs=2)
    assert "R128_ALBUM_GAIN" in tags and not any(k.startswith("REPLAYGAIN") for k in tags)
    if lossy_encoder.encoder_missing("aac") is None:
        prof = put_profile(client, opus={"enabled": True, "codec": "aac", "replaygain": "album",
                                         "base_path": str(settings.export_mp3)})
        run = run_export(client, plan(client, ("opus",), [loud], profile=prof))
        assert run["totals"]["verified"] == 2
        m = MP4(settings.export_mp3 / "Lou" / "Loud" / "01. l1.m4a")
        assert float(bytes(m["----:com.apple.iTunes:replaygain_track_gain"][0]).decode().split()[0]) == pytest.approx(
            rg, abs=0.05)
        assert "----:com.apple.iTunes:replaygain_album_peak" in m


@needs_opus
def test_96k_source_becomes_48k_opus(client, settings):
    src = settings.source / "Acquisti" / "HiRes"
    unique_flac(src / "01 hi.flac", 500, [("ARTIST", "Hi"), ("ALBUM", "Res"), ("TITLE", "hi"), ("TRACKNUMBER", "1")],
                rate=96000)
    _open(client, "Acquisti")
    prof = put_profile(client, opus={"enabled": True})
    run = run_export(client, plan(client, ("opus",), None, profile=prof))
    assert run["totals"]["verified"] == 1
    out = next(settings.export_mp3.rglob("*.opus"))
    if shutil.which("ffprobe"):
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate",
             "-of", "default=nw=1:nk=1", str(out)], capture_output=True, text=True, check=True)
        assert r.stdout.strip() == "48000"
    assert abs(OggOpus(out).info.length - 0.4) < 0.1


def test_ffmpeg_arguments():
    cfg = OpusConfig()
    a = lossy_encoder.ffmpeg_args(Path("a.flac"), Path("o.opus"), cfg, 96000, 2)
    assert a[
        a.index("-c:a"): a.index("-c:a") + 10] == ["-c:a", "libopus", "-b:a", "160k", "-vbr", "on", "-compression_level", "10", "-ar", "48000"]
    assert "osr=48000" in a[a.index("-af") + 1]
    a = lossy_encoder.ffmpeg_args(Path("a.flac"), Path("o.m4a"), OpusConfig(codec="aac"), 88200, 6)
    assert a[a.index("-c:a"): a.index("-c:a") + 6] == ["-c:a", "aac", "-b:a", "256k", "-f", "ipod"]
    assert "osr=44100" in a[a.index("-af") + 1] and a[a.index("-ac") + 1] == "2"
    v = lossy_encoder.ffmpeg_args(Path("a.flac"), Path("o.m4a"), OpusConfig(codec="aac", mode="vbr"), 44100, 2)
    assert "-q:a" in v and "-b:a" not in v and "-af" not in v


def test_missing_encoder_is_a_plan_error(client, library, settings, monkeypatch):
    open_ws(client)
    prof = put_profile(client, opus={"enabled": True})
    monkeypatch.setattr(lossy_encoder, "_encoder_names", lambda: frozenset({"aac"}))
    pl = plan(client, ("opus",), [album_id(client, "Blue")], profile=prof)
    assert not pl["ok"] and any("libopus" in e for e in pl["errors"])


@needs_opus
def test_same_base_path_and_other_template_keeps_old_files(client, library, settings):
    """MP3 and Opus share a base path: no conflict (other extension)."""
    open_ws(client)
    base = str(settings.export_mp3)
    prof = put_profile(client, opus={"enabled": True, "base_path": base})
    blue = album_id(client, "Blue")
    pl = plan(client, ("mp3", "opus"), [blue], profile=prof)
    assert pl["ok"] and pl["existing_count"] == 0
    paths = sorted(i["path"] for i in pl["items"])
    assert paths == ["Rina/Blue/01. E=mc2.mp3", "Rina/Blue/01. E=mc2.opus"]
    run = run_export(client, pl)
    assert run["totals"]["verified"] == 2
    h = {r.destination: r for r in hist_rows(client) if r.kind == "track"}
    assert h["opus"].base_path == h["mp3"].base_path == base
    # a different template for Opus only writes a new file and leaves the old one where it is
    prof2 = put_profile(client, opus={"enabled": True, "base_path": base, "template": "Phone/{album}/{track:02}"})
    pl2 = plan(client, ("mp3", "opus"), [blue], profile=prof2)
    assert "previous_exports" not in pl2  # DESIGN 14.2: no previous exports in other paths
    run_export(client, pl2, conflict="skip")
    assert Path(h["opus"].dest_path).exists() and Path(h["mp3"].dest_path).exists()
    assert (settings.export_mp3 / "Phone" / "Blue" / "01.opus").is_file()


@needs_opus
def test_opus_cover_jpg_and_no_extras(client, library, settings):
    open_ws(client)
    prof = put_profile(
        client, flac={"extra_files": True}, opus={"enabled": True, "cover_jpg": True},
    )
    pl = plan(client, ("opus",), [album_id(client, "Blue")], profile=prof)
    assert pl["extras"] == [] and [c["path"] for c in pl["covers"]] == ["Rina/Blue/cover.jpg"]
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0
    assert (settings.export_mp3 / "Rina" / "Blue" / "cover.jpg").is_file()
    assert not list(settings.export_mp3.rglob("*.pdf"))


def test_settings_roundtrip_with_opus(client, settings):
    from flacflow.core import settings_io

    put_profile(client, opus={"enabled": True, "codec": "aac", "playlist": True, "bitrate": 192})
    with Session(client.app.state.engine) as s:
        doc = settings_io.export_document(s, settings)
    x = next(p for p in doc["export_profiles"] if p["name"] == "Standard")
    assert x["opus"]["codec"] == "aac" and x["opus"]["playlist"] is True and x["opus"]["bitrate"] == 192
    with Session(client.app.state.engine) as s:
        res = settings_io.import_document(s, doc, "replace", settings)
    assert not res.get("errors")
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    assert prof["opus"]["codec"] == "aac" and prof["opus"]["bitrate"] == 192 and prof["opus"]["enabled"]


def test_settings_import_without_opus_and_with_foreign_base_path(client, settings):
    from flacflow.core import settings_io

    with Session(client.app.state.engine) as s:
        doc = settings_io.export_document(s, settings)
    for x in doc["export_profiles"]:
        x.pop("opus")
    doc["export_profiles"].append({
        "name": "Portable", "flac": {}, "mp3": {}, "opus": {"enabled": True, "base_path": "/mnt/elsewhere/opus"},
    })
    with Session(client.app.state.engine) as s:
        parsed = settings_io.parse_document(doc, settings)
        settings_io.validate_against(s, parsed, "merge", settings)
        assert not parsed.errors, parsed.errors
        port = next(x for x in parsed.exports if x["name"] == "Portable")
        assert port["opus"]["enabled"] is True and port["opus"]["base_path"] == ""  # no default folder here
        assert any("Telefono" in w for w in txt(parsed.warnings))
        std = next(x for x in parsed.exports if x["name"] == "Standard")
        assert std["opus"]["enabled"] is False  # an older document: the default, disabled


# ------------------------------------------------------------------ playlists (13.11)


def test_playlist_content_order_and_history(client, library, settings):
    open_ws(client)
    prof = put_profile(client, flac={"playlist": True})
    night = album_id(client, "Night")
    pl = plan(client, ("flac",), [night], profile=prof)
    assert [p["path"] for p in pl["playlists"]] == ["Yuki/Night/Night.m3u8"]
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0 and run["by_kind"]["playlist"]["verified"] == 1
    out = settings.export_flac / "Yuki" / "Night" / "Night.m3u8"
    raw = out.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and raw.endswith(b"\n") and b"\r" not in raw
    lines = raw.decode("utf-8").splitlines()
    assert lines[0] == "#EXTM3U"
    assert lines[1:] == [
        "#EXTINF:0,Yuki - T11", "Disc 1/01. T11.flac",
        "#EXTINF:0,Yuki - T12", "Disc 1/02. T12.flac",
        "#EXTINF:0,Yuki - T21", "Disc 2/01. T21.flac",
        "#EXTINF:0,Yuki - T22", "Disc 2/02. T22.flac",
    ]
    for rel in lines[2::2]:  # every entry is a real file next to the playlist, forward slashes
        assert (out.parent / rel).is_file() and "\\" not in rel
    with Session(client.app.state.engine) as s:
        h = s.exec(select(HistoryFile).where(HistoryFile.kind == "playlist")).one()
        assert h.dest_path == str(out) and h.status == "verified" and h.size == len(raw) and h.src_rel == ""
        assert h.album_folder_rel.endswith("Night") and h.album_title == "Night"
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    assert [i["status"] for i in items if i["kind"] == "playlist"] == ["verified"]


def test_playlist_is_off_by_default_and_per_destination(client, library, settings):
    open_ws(client)
    prof = put_profile(client, mp3={"playlist": True})
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Blue")], profile=prof)
    assert [(p["destination"], p["path"]) for p in pl["playlists"]] == [("mp3", "Rina/Blue/Blue.m3u8")]
    assert plan(client, ("flac",), [album_id(client, "Blue")], profile=prof)["playlists"] == []


def test_playlist_names_do_not_clash_in_a_shared_folder(client, library, settings):
    open_ws(client)
    base = str(settings.export_flac)
    prof = put_profile(client, flac={"playlist": True}, mp3={"playlist": True, "base_path": base})
    pl = plan(client, ("flac", "mp3"), [album_id(client, "Blue")], profile=prof)
    assert pl["ok"]
    assert sorted(p["path"] for p in pl["playlists"]) == ["Rina/Blue/Blue (MP3).m3u8", "Rina/Blue/Blue.m3u8"]
    run_export(client, pl)
    flac_pl = (settings.export_flac / "Rina/Blue/Blue.m3u8").read_text()
    mp3_pl = (settings.export_flac / "Rina/Blue/Blue (MP3).m3u8").read_text()
    assert "01. E=mc2.flac" in flac_pl and "01. E=mc2.mp3" in mp3_pl and ".mp3" not in flac_pl


def test_playlist_for_split_album_lists_only_its_group(client, library, settings):
    open_ws(client)
    night = album_id(client, "Night")
    tracks = client.get(f"/api/albums/{night}/tracks").json()["tracks"]
    r = client.post("/api/tracks/edit", json={"items": [
        {"track_id": tracks[0]["id"], "ops": [{"op": "set", "key": "ARTIST", "values": ["Other"]}]}]})
    assert r.status_code == 200, r.text
    prof = put_profile(client, flac={"playlist": True})
    pl = plan(client, ("flac",), [night], profile=prof)
    assert sorted(p["path"] for p in pl["playlists"]) == ["Other/Night/Disc 1/Night.m3u8", "Yuki/Night/Night.m3u8"]
    run_export(client, pl)
    solo = (settings.export_flac / "Other/Night/Disc 1/Night.m3u8").read_text().splitlines()
    assert solo == ["#EXTM3U", "#EXTINF:0,Other - T11", "01. T11.flac"]
    rest = (settings.export_flac / "Yuki/Night/Night.m3u8").read_text().splitlines()
    assert len(rest) == 1 + 2 * 3 and all("T11" not in x for x in rest)


def test_playlist_not_written_when_a_track_fails(client, library, settings, monkeypatch):
    from flacflow.core.export import runner

    open_ws(client)
    prof = put_profile(client, flac={"playlist": True})
    pl = plan(client, ("flac",), [album_id(client, "Live")], profile=prof)
    real = runner.verify_flac
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        return (False, "boom") if calls["n"] == 1 else real(*a, **k)

    monkeypatch.setattr(runner, "verify_flac", flaky)
    run = run_export(client, pl)
    assert run["totals"]["verify_failed"] == 1
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    pls = [i for i in items if i["kind"] == "playlist"]
    assert pls[0]["status"] == "skipped" and not list(settings.export_flac.rglob("*.m3u8"))
    assert not [h for h in hist_rows(client) if h.kind == "playlist"]


@needs_opus
def test_playlist_for_opus_lists_relative_opus_files(client, library, settings):
    open_ws(client)
    prof = put_profile(client, opus={"enabled": True, "playlist": True, "base_path": str(settings.export_mp3)})
    run = run_export(client, plan(client, ("opus",), [album_id(client, "Live")], profile=prof))
    assert run["totals"]["error"] == 0
    txt = (settings.export_mp3 / "Quartet" / "Live" / "Live.m3u8").read_text().splitlines()
    assert txt[0] == "#EXTM3U" and txt[2] == "Disc 1/01. x11.opus" and txt[-1] == "Disc 2/03. x23.opus"
    assert [h for h in hist_rows(client) if h.kind == "playlist" and h.destination == "opus"]


def test_playlist_builder_edge_cases():
    from flacflow.core.export.playlists import Entry, build_m3u8

    data = build_m3u8([
        Entry("b/02.mp3", 61.4, "A\nB", "Second", 1, 2, 1),
        Entry("b/01.mp3", 0, "", "", 1, 1, 0),
    ]).decode()
    assert data == "#EXTM3U\n#EXTINF:-1,01.mp3\nb/01.mp3\n#EXTINF:61,A B - Second\nb/02.mp3\n"
