"""FLAC ridotto (DESIGN 14.8) and media server scans (DESIGN 14.9)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import txt, wait_loaded, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from sqlmodel import Session, select
from synth import music_like, normalize
from synth import write_flac as synth_flac
from test_export import plan, run_export

from flacflow.core import media_servers as ms
from flacflow.core.export import flac_lite, planner
from flacflow.core.export.flac_lite import decide, ffmpeg_args, write_flac_lite
from flacflow.core.export.images import CoverOptions
from flacflow.core.export.profiles import FlacLiteConfig
from flacflow.core.export.verify import verify_flac_lite
from flacflow.db.models import ExportItem, ExportProfile, ExportRun, HistoryFile, MediaServer
from flacflow.main import create_app
from flacflow.settings import Settings

COVER = CoverOptions("source")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """One export root (tmp/export) holding the FLAC and MP3 folders: FLAC ridotto gets a sibling default."""
    src = tmp_path / "source"
    src.mkdir()
    return Settings(source=src, export_flac=tmp_path / "export" / "flac", export_mp3=tmp_path / "export" / "mp3",
                    export_roots=str(tmp_path / "export"), config=tmp_path / "config")


def hires(path: Path, rate: int, bits: int, seconds: float = 0.6, seed: int = 3) -> Path:
    x = normalize(music_like(rate, seconds, seed))
    return synth_flac(path, x, rate, bits)


def info(path: Path):
    f = FLAC(path)
    return int(f.info.sample_rate), int(f.info.bits_per_sample), int(f.info.channels), int(f.info.md5_signature)


def flac_t(path: Path) -> bool:
    return subprocess.run(["flac", "-t", "-s", str(path)], capture_output=True).returncode == 0


def lite(**kw) -> FlacLiteConfig:
    return FlacLiteConfig(enabled=True, **kw)


# ------------------------------------------------------------------ decisions


@pytest.mark.parametrize(
    ("rate", "bits", "kw", "out", "convert"),
    [
        (44100, 16, {}, (44100, 16), False),
        (48000, 16, {}, (48000, 16), False),
        (96000, 24, {}, (48000, 16), True),
        (192000, 24, {}, (48000, 16), True),
        (88200, 24, {}, (44100, 16), True),
        (176400, 24, {}, (44100, 16), True),
        (44100, 24, {}, (44100, 16), True),  # only the depth is reduced
        (96000, 16, {}, (48000, 16), True),  # only the rate
        (44100, 24, {"limit_rate": False}, (44100, 16), True),
        (96000, 24, {"limit_rate": False}, (96000, 16), True),  # "only 16 bit, keep the rate"
        (96000, 24, {"limit_depth": False}, (48000, 24), True),
        (96000, 24, {"limit_rate": False, "limit_depth": False}, (96000, 24), False),
        (96000, 16, {"limit_rate": False}, (96000, 16), False),
    ],
)
def test_decisions(rate, bits, kw, out, convert):
    d = decide(lite(**kw), rate, bits)
    assert (d.rate, d.depth) == out and d.convert is convert


def test_default_config_is_disabled_with_compression_8():
    c = FlacLiteConfig()
    assert (c.enabled, c.limit_rate, c.limit_depth, c.compression) == (False, True, True, 8)
    with pytest.raises(ValueError):
        FlacLiteConfig(compression=9)


def test_ffmpeg_args_per_case(tmp_path):
    d = decide(lite(), 96000, 24)
    a = ffmpeg_args(Path("a.flac"), Path("b.flac"), lite(compression=3), d)
    af = a[a.index("-af") + 1]
    assert "osr=48000" in af and "dither_method=triangular" in af and "out_sample_fmt=s16" in af
    assert a[a.index("-compression_level") + 1] == "3"
    d24 = decide(lite(limit_depth=False), 96000, 24)
    a24 = ffmpeg_args(Path("a.flac"), Path("b.flac"), lite(limit_depth=False), d24)
    assert "dither_method" not in a24[a24.index("-af") + 1] and "24" in a24


# ------------------------------------------------------------------ writing


def write(src: Path, dest: Path, cfg: FlacLiteConfig, rate: int, bits: int, tags=None):
    tags = tags if tags is not None else {"TITLE": ["Uno"], "ARTIST": ["Yuki"]}
    d = write_flac_lite(src, dest, tags, [], COVER, cfg, rate, bits)
    return d, tags


def test_passthrough_keeps_audio_and_rewrites_tags(tmp_path):
    src = hires(tmp_path / "s.flac", 44100, 16)
    dest = tmp_path / "o" / "x.flac"
    d, _ = write(src, dest, lite(), 44100, 16, {"TITLE": ["Nuovo"], "ALBUM": ["A"]})
    assert not d.convert
    assert info(dest) == info(src)  # same STREAMINFO, MD5 of the audio included
    assert dict(FLAC(dest).tags) == {"title": ["Nuovo"], "album": ["A"]}
    assert flac_t(dest)


def test_24_96_becomes_16_48(tmp_path):
    src = hires(tmp_path / "s.flac", 96000, 24)
    dest = tmp_path / "o.flac"
    d, tags = write(src, dest, lite(), 96000, 24)
    assert d.convert
    sr, bits, ch, md5 = info(dest)
    assert (sr, bits, ch) == (48000, 16, 2) and md5 != 0
    assert abs(FLAC(dest).info.length - FLAC(src).info.length) < 0.05
    assert flac_t(dest) and FLAC(dest)["title"] == ["Uno"]


def test_24_88_becomes_16_44(tmp_path):
    src = hires(tmp_path / "s.flac", 88200, 24)
    dest = tmp_path / "o.flac"
    write(src, dest, lite(), 88200, 24)
    assert info(dest)[:2] == (44100, 16)


def test_24_44_keep_rate_only_depth(tmp_path):
    src = hires(tmp_path / "s.flac", 44100, 24)
    dest = tmp_path / "o.flac"
    write(src, dest, lite(), 44100, 24)
    assert info(dest)[:2] == (44100, 16)


def test_only_depth_limit_keeps_96k(tmp_path):
    src = hires(tmp_path / "s.flac", 96000, 24)
    dest = tmp_path / "o.flac"
    write(src, dest, lite(limit_rate=False), 96000, 24)
    assert info(dest)[:2] == (96000, 16)


def test_only_rate_limit_keeps_24_bit(tmp_path):
    src = hires(tmp_path / "s.flac", 96000, 24)
    dest = tmp_path / "o.flac"
    write(src, dest, lite(limit_depth=False), 96000, 24)
    assert info(dest)[:2] == (48000, 24) and flac_t(dest)


def test_compression_level_changes_the_size(tmp_path):
    src = hires(tmp_path / "s.flac", 96000, 24, seconds=2.0)
    sizes = {}
    for level in (0, 8):
        dest = tmp_path / f"o{level}.flac"
        write(src, dest, lite(compression=level), 96000, 24)
        sizes[level] = dest.stat().st_size
    assert sizes[0] > sizes[8]


def test_failed_encode_leaves_no_temp(tmp_path):
    bad = tmp_path / "bad.flac"
    bad.write_bytes(b"not audio")
    dest = tmp_path / "out" / "o.flac"
    with pytest.raises(Exception):  # noqa: B017, PT011
        write_flac_lite(bad, dest, {}, [], COVER, lite(), 96000, 24)
    assert not dest.exists() and not [p for p in (tmp_path / "out").iterdir()]


# ------------------------------------------------------------------ verification


def test_verify_converted_file(tmp_path):
    src = hires(tmp_path / "s.flac", 96000, 24)
    dest = tmp_path / "o.flac"
    d, tags = write(src, dest, lite(), 96000, 24)
    dur = FLAC(src).info.length
    assert verify_flac_lite(src, dest, tags, [], COVER, d, dur, 2) == (True, None)
    # wrong expectation: the file is not what the decision says
    wrong = decide(lite(limit_rate=False), 96000, 24)
    ok, msg = verify_flac_lite(src, dest, tags, [], COVER, wrong, dur, 2)
    assert not ok and "Frequenza" in txt(msg or "")
    ok, msg = verify_flac_lite(src, dest, {"TITLE": ["altro"]}, [], COVER, d, dur, 2)
    assert not ok and "Tag" in txt(msg or "")


def test_verify_runs_flac_t_and_catches_damage(tmp_path):
    src = hires(tmp_path / "s.flac", 96000, 24, seconds=1.0)
    dest = tmp_path / "o.flac"
    d, tags = write(src, dest, lite(), 96000, 24)
    raw = bytearray(dest.read_bytes())
    raw[len(raw) // 2] ^= 0xFF  # damage a frame in the middle of the audio
    dest.write_bytes(bytes(raw))
    ok, msg = verify_flac_lite(src, dest, tags, [], COVER, d, FLAC(src).info.length, 2)
    assert not ok and "flac -t" in txt(msg or "")


def test_verify_passthrough_uses_flac_checks(tmp_path):
    src = hires(tmp_path / "s.flac", 44100, 16)
    dest = tmp_path / "o.flac"
    d, tags = write(src, dest, lite(), 44100, 16)
    assert verify_flac_lite(src, dest, tags, [], COVER, d, 0.6, 2) == (True, None)
    other = hires(tmp_path / "other.flac", 44100, 16, seed=9)
    dest.write_bytes(other.read_bytes())  # a different audio: the MD5 differs from the source
    ok, msg = verify_flac_lite(src, dest, tags, [], COVER, d, 0.6, 2)
    assert not ok and "MD5" in txt(msg or "")


# ------------------------------------------------------------------ profiles / API


def prof_body(prof: dict, **lite_over) -> dict:
    return {
        "name": prof["name"],
        "flac": {**prof["flac"], "extra_files": False},
        "mp3": prof["mp3"],
        "opus": prof["opus"],
        "flac_lite": {**prof["flac_lite"], **lite_over},
    }


def get_std(client: TestClient) -> dict:
    return next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")


def put_lite(client: TestClient, **over) -> dict:
    prof = get_std(client)
    r = client.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof, **over))
    assert r.status_code == 200, r.text
    return r.json()


def test_profile_defaults_and_validation(client, settings):
    prof = get_std(client)
    lt = prof["flac_lite"]
    assert lt["enabled"] is False and lt["compression"] == 8 and lt["limit_rate"] and lt["limit_depth"]
    assert lt["base_path"] == str(settings.default_base("flac_lite"))
    assert "flac_lite" in client.get("/api/settings/export").json()["default_bases"]
    r = client.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof, compression=12))
    assert r.status_code == 422
    r = client.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof, base_path="/etc/x"))
    assert r.status_code == 400
    ok = put_lite(client, enabled=True, compression=5, limit_rate=False)
    assert ok["flac_lite"]["compression"] == 5 and ok["flac_lite"]["limit_rate"] is False
    dup = client.post(f"/api/export-profiles/{prof['id']}/duplicate").json()
    assert dup["flac_lite"]["compression"] == 5


def test_migration_0019(tmp_path):
    from alembic import command
    from sqlalchemy import inspect, text

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0018")
        conn.execute(text("INSERT INTO exportprofile (name, position, flac, mp3, opus) VALUES ('Old', 0, '{}', '{}', '{}')"))
        conn.execute(text("INSERT INTO exportrun (workspace_id, profile_name, destinations, policy, status, created_at) "
                          "VALUES (1, 'Old', '[\"flac\"]', 'skip', 'done', '2026-01-01 00:00:00')"))
    run_migrations(engine)
    with Session(engine) as s:
        p = s.exec(select(ExportProfile)).one()
        assert p.flac_lite == {} and FlacLiteConfig(**p.flac_lite).enabled is False
        run = s.exec(select(ExportRun)).one()
        assert run.media_report is None
    insp = inspect(engine)
    assert "mediaserver" in insp.get_table_names()
    assert {"id", "name", "kind", "enabled", "config", "destinations", "path_map", "timeout"} <= {
        c["name"] for c in insp.get_columns("mediaserver")
    }


def test_settings_export_import_round_trip(client):
    put_lite(client, enabled=True, compression=2, limit_depth=False)
    doc = client.get("/api/settings/file").json()
    assert doc["export_profiles"][0]["flac_lite"]["compression"] == 2
    put_lite(client, enabled=False, compression=8)
    r = client.post("/api/settings/file/import", json={"mode": "replace", "document": doc})
    assert r.status_code == 200, r.text
    lt = get_std(client)["flac_lite"]
    assert lt["compression"] == 2 and lt["enabled"] is True and lt["limit_depth"] is False


# ------------------------------------------------------------------ planner / runner integration


@pytest.fixture
def hi_source(settings) -> Path:
    base = settings.source / "Hi" / "Nova"
    tags = [("ARTIST", "Mira"), ("ALBUM", "Nova"), ("DATE", "2024")]
    specs = [(1, 96000, 24), (2, 88200, 24), (3, 44100, 16), (4, 44100, 24)]
    for n, rate, bits in specs:
        p = hires(base / f"{n:02d}.flac", rate, bits, seed=n)
        f = FLAC(p)
        f.add_tags() if f.tags is None else None
        for k, v in [*tags, ("TITLE", f"T{n}"), ("TRACKNUMBER", f"{n}/4")]:
            f.tags.append((k, v))
        f.save()
    return base


def open_hi(client: TestClient) -> None:
    assert client.post("/api/workspace/open", json={"path": "Hi"}).status_code == 202
    wait_loaded(client)


def test_plan_and_export_flac_lite(client, hi_source, settings):
    prof = put_lite(client, enabled=True)
    open_hi(client)
    pl = plan(client, ("flac", "flac_lite"), profile=prof)
    assert pl["labels"]["flac_lite"] == "FLAC ridotto"
    lite_items = [i for i in pl["items"] if i["destination"] == "flac_lite"]
    assert len(lite_items) == 4 and all(i["path"].endswith(".flac") for i in lite_items)
    assert any("FLAC ridotto" in w and "3 tracce" in w for w in pl["warnings"])
    # same template, different bases: no collision
    assert not any(i["errors"] for i in pl["items"])
    run = run_export(client, pl)
    assert run["status"] == "done" and run["totals"]["error"] == 0 and run["totals"]["verify_failed"] == 0
    assert run["by_destination"]["flac_lite"]["verified"] == 4
    assert run["labels"]["flac_lite"] == "FLAC ridotto"
    out = settings.default_base("flac_lite") / "Mira" / "[2024] Nova"
    got = {p.name: info(p)[:2] for p in sorted(out.iterdir()) if p.suffix == ".flac"}
    assert sorted(got.values()) == sorted([(48000, 16), (44100, 16), (44100, 16), (44100, 16)])
    # the within-limits file is the same audio as the full FLAC destination
    src16 = FLAC(hi_source / "03.flac").info.md5_signature
    lite16 = next(p for p in out.iterdir() if p.name.startswith("03"))
    assert FLAC(lite16).info.md5_signature == src16
    with Session(client.app.state.engine) as s:
        hist = s.exec(select(HistoryFile).where(HistoryFile.destination == "flac_lite")).all()
        assert len(hist) == 4 and {h.status for h in hist} == {"verified"}
        items = s.exec(select(ExportItem).where(ExportItem.destination == "flac_lite")).all()
        assert all(i.verify_enabled and i.status == "verified" for i in items)


def test_flac_lite_verification_failure_is_reported(client, hi_source, monkeypatch):
    prof = put_lite(client, enabled=True)
    open_hi(client)
    real = flac_lite.encode

    def broken(src, out, cfg, d, registry=None, check_cancel=None):  # noqa: ANN001, ANN202
        real(src, out, cfg, d, registry, check_cancel)
        raw = bytearray(out.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        out.write_bytes(bytes(raw))

    monkeypatch.setattr(flac_lite, "encode", broken)
    pl = plan(client, ("flac_lite",), profile=prof)
    run = run_export(client, pl)
    assert run["totals"]["verify_failed"] >= 1
    with Session(client.app.state.engine) as s:
        hist = s.exec(select(HistoryFile).where(HistoryFile.destination == "flac_lite")).all()
        assert all(h.sha256 for h in hist) and len(hist) == run["by_destination"]["flac_lite"].get("verified", 0)


def test_destination_off_is_not_in_default_check(client, library):
    open_ws_library(client)
    st = client.get("/api/destination-check").json()
    assert "flac_lite" not in (st.get("destinations") or [])


def open_ws_library(client: TestClient) -> None:
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    wait_loaded(client)


def test_destination_check_reruns_after_an_export(client, library):
    open_ws_library(client)
    wait_dest_check(client)
    rows = client.get("/api/albums").json()
    assert all(a["dest_check"] is None for a in rows)  # nothing at the destination yet
    run_export(client, plan(client, ("flac", "mp3")))
    # no manual request: the server checks again by itself when the export finishes
    end = time.time() + 20
    while time.time() < end:
        rows = client.get("/api/albums").json()
        if any(a["dest_check"] for a in rows):
            break
        time.sleep(0.1)
    exported = next(a for a in rows if a["dest_check"])
    assert exported["dest_check"]["present"]
    # the album page (track list and album summary) carries the same badges
    tracks = client.get(f"/api/albums/{exported['id']}/tracks").json()
    assert tracks["album"]["dest_check"] == exported["dest_check"]
    assert client.get(f"/api/albums/{exported['id']}").json()["dest_check"] == exported["dest_check"]


def wait_dest_check(client: TestClient) -> None:
    def done():
        st = client.get("/api/destination-check").json()
        return not st["running"] and st["signature"]

    wait_until(done, 60, what="the destination check")


def test_destination_check_and_overlap_with_flac_lite(client, hi_source, settings):
    # sharing the FLAC base with the same template: the planner reports the collision
    prof = put_lite(client, enabled=True, base_path=str(settings.export_flac))
    open_hi(client)
    pl = plan(client, ("flac", "flac_lite"), profile=prof)
    assert not pl["ok"] or any(i["errors"] for i in pl["items"])
    assert any("FLAC ridotto" in e or "Stesso file di destinazione" in e for i in pl["items"] for e in i["errors"])
    # a template of its own on the same base is fine
    prof = put_lite(client, enabled=True, base_path=str(settings.export_flac),
                    template="{albumartist|artist} (ridotto)/{album}/{track:02}. {title}")
    pl = plan(client, ("flac", "flac_lite"), profile=prof)
    assert pl["ok"]
    run_export(client, pl)
    # the destination check at load now finds the album in both places, with the new label
    assert client.delete("/api/workspace").status_code == 204
    open_hi(client)
    client.post("/api/destination-check", json={"profile_id": prof["id"], "destinations": ["flac", "flac_lite"]})
    end = time.time() + 60  # generous: the suite also runs in parallel on a loaded runner
    st = {}
    while time.time() < end:
        st = client.get("/api/destination-check").json()
        if not st["running"] and st["signature"]:
            break
        time.sleep(0.05)
    assert not st["running"] and st["signature"], st
    rows = client.get("/api/albums").json()
    chk = next(a for a in rows if a["name"] == "Nova")["dest_check"]
    assert chk is not None, rows
    labels = {p["label"] for p in chk["present"]}
    assert {"FLAC", "FLAC ridotto"} <= labels
    assert not chk["duplicates"] or all(d["destination"] == "flac" for d in chk["duplicates"])


def test_planner_label_and_extension():
    assert planner.EXT["flac_lite"] == "flac"


# ------------------------------------------------------------------ media servers: requests


def test_map_path_longest_prefix_and_boundaries():
    pm = [{"from": "/music", "to": "/data"}, {"from": "/music/lite", "to": "/srv/lite"}]
    assert ms.map_path("/music/flac/A/B", pm) == "/data/flac/A/B"
    assert ms.map_path("/music/lite/A", pm) == "/srv/lite/A"
    assert ms.map_path("/musical/A", pm) is None  # a prefix is a whole path segment
    assert ms.map_path("/music", pm) == "/data"
    assert ms.map_path("/any/where", []) == "/any/where"
    assert ms.map_path("/music/A/B", [{"from": "/music", "to": "D:\\Musica"}]) == "D:\\Musica\\A\\B"


def test_clean_path_map_validation():
    assert ms.clean_path_map([{"from": "/music/", "to": "/data/"}]) == [{"from": "/music", "to": "/data"}]
    for bad in ([{"from": "music", "to": "/x"}], [{"from": "/a/../b", "to": "/x"}], [{"from": "/a", "to": ""}], "x"):
        with pytest.raises(ValueError):
            ms.clean_path_map(bad)


def test_navidrome_request_auth():
    cfg = ms.clean_config("navidrome", {"url": "http://nd:4533/", "username": "lu", "secret": "S3cretValue"})
    plan_ = ms.build_scan("navidrome", cfg, ["/music/flac/A"], [], salt="abc123")
    (req,) = plan_.requests
    u = urlsplit(req.url)
    assert (req.method, u.path, u.netloc) == ("GET", "/rest/startScan.view", "nd:4533")
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert q["u"] == "lu" and q["s"] == "abc123" and q["f"] == "json" and q["c"] == "FlacFlow"
    assert q["t"] == hashlib.md5(b"S3cretValueabc123").hexdigest() and "p" not in q  # token + salt, never the password
    assert "S3cretValue" not in req.url


def test_jellyfin_requests_partial_full_and_unmapped():
    cfg = ms.clean_config("jellyfin", {"url": "http://jf:8096", "secret": "KEY", "scan": "partial"})
    pm = [{"from": "/music", "to": "/media"}]
    p = ms.build_scan("jellyfin", cfg, ["/music/flac/A/B", "/music/flac/C"], pm)
    (req,) = p.requests
    assert req.method == "POST" and req.url == "http://jf:8096/Library/Media/Updated"
    assert req.headers["X-Emby-Token"] == "KEY" and req.headers["Content-Type"] == "application/json"
    assert json.loads(req.body) == {"Updates": [
        {"Path": "/media/flac/A/B", "UpdateType": "Modified"}, {"Path": "/media/flac/C", "UpdateType": "Modified"}]}
    assert p.scanned == 2
    # a folder outside the mapping: full refresh, with a note
    p = ms.build_scan("jellyfin", cfg, ["/music/a", "/elsewhere/b"], pm)
    assert [r.url for r in p.requests] == ["http://jf:8096/Library/Refresh"] and p.requests[0].body is None
    assert p.notes and "non mappato" in txt(p.notes[0])
    full = ms.clean_config("jellyfin", {"url": "http://jf:8096", "secret": "KEY", "scan": "full"})
    assert ms.build_scan("jellyfin", full, ["/music/a"], pm).requests[0].url.endswith("/Library/Refresh")
    many = ms.build_scan("jellyfin", cfg, [f"/music/{i}" for i in range(ms.MAX_PATHS + 1)], pm)
    assert many.requests[0].url.endswith("/Library/Refresh")


def test_plex_requests_sections_and_paths():
    cfg = ms.clean_config("plex", {"url": "http://plex:32400/", "secret": "TOK", "sections": "2, 5", "scan": "partial"})
    assert cfg["sections"] == ["2", "5"]
    pm = [{"from": "/music", "to": "/data/Musica"}]
    p = ms.build_scan("plex", cfg, ["/music/flac/Yuki & Co/Night"], pm)
    assert len(p.requests) == 2
    r0 = p.requests[0]
    assert r0.method == "GET" and r0.headers["X-Plex-Token"] == "TOK" and "TOK" not in r0.url
    u = urlsplit(r0.url)
    assert u.path == "/library/sections/2/refresh"
    assert parse_qs(u.query)["path"] == ["/data/Musica/flac/Yuki & Co/Night"]
    assert "/library/sections/5/refresh?path=" in p.requests[1].url
    assert [urlsplit(r.url).query for r in ms.build_scan("plex", {**cfg, "scan": "full"}, ["/music/a"], pm).requests] == ["", ""]
    with pytest.raises(ValueError):
        ms.clean_config("plex", {"url": "http://p", "secret": "t", "sections": []})
    with pytest.raises(ValueError):
        ms.clean_config("plex", {"url": "http://p", "secret": "t", "sections": ["a"]})


def test_response_checks():
    ok = json.dumps({"subsonic-response": {"status": "ok"}}).encode()
    bad = json.dumps({"subsonic-response": {"status": "failed", "error": {"code": 40, "message": "Wrong username or password"}}}).encode()
    req = ms.Req("GET", "http://x/rest/startScan.view")
    ms.execute("navidrome", [req], 1, lambda r, t: (200, ok))
    with pytest.raises(ms.MediaServerError, match="Wrong username"):
        ms.execute("navidrome", [req], 1, lambda r, t: (200, bad))  # HTTP 200 with an API error
    with pytest.raises(ms.MediaServerError, match="credenziali"):
        ms.execute("jellyfin", [req], 1, lambda r, t: (401, b""))
    calls = []

    def flaky(r, t):  # noqa: ANN001, ANN202
        calls.append(1)
        return (503, b"") if len(calls) == 1 else (204, b"")

    ms.execute("jellyfin", [req], 1, flaky)
    assert len(calls) == 2  # one retry on a 5xx


def test_network_errors_are_italian_without_python_details():
    import socket
    import ssl
    import urllib.error

    req = ms.Req("GET", "http://x/rest/ping.view")

    def failing(exc):  # noqa: ANN001, ANN202
        def send(r, t):  # noqa: ANN001, ANN202
            raise exc

        return send

    cases = [
        (urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")), "connessione rifiutata"),
        (urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided")), "indirizzo non trovato"),
        (urllib.error.URLError(TimeoutError("timed out")), "tempo scaduto"),
        (TimeoutError("timed out"), "tempo scaduto"),
        (urllib.error.URLError(ssl.SSLCertVerificationError("bad cert")), "TLS"),
        (OSError("boom"), "raggiungibile"),
    ]
    for exc, text in cases:
        with pytest.raises(ms.MediaServerError) as e:
            ms.execute("jellyfin", [req], 1, failing(exc))
        assert text in str(e.value) and "Errno" not in str(e.value) and "Error" not in str(e.value)
    with pytest.raises(ms.MediaServerError, match="indirizzo non trovato"):
        ms.execute("jellyfin", [req], 1, lambda r, t: (404, b""))


# ------------------------------------------------------------------ media servers: API


class FakeServer:
    """Records the requests the hub would send; optional failure or blocking."""

    def __init__(self) -> None:
        self.calls: list[ms.Req] = []
        self.status = 200
        self.body = b""
        self.gate: threading.Event | None = None
        self.entered = threading.Event()

    def __call__(self, req: ms.Req, timeout: float) -> tuple[int, bytes]:
        self.calls.append(req)
        self.entered.set()
        if self.gate is not None:
            self.gate.wait(30)
        body = self.body
        if not body and "startScan" in req.url or "ping.view" in req.url:
            body = json.dumps({"subsonic-response": {"status": "ok"}}).encode()
        return self.status, body


@pytest.fixture
def fake(client) -> FakeServer:
    f = FakeServer()
    client.app.state.media_servers.transport = f
    return f


def add_server(client: TestClient, **over) -> dict:
    body = {"name": "Navi", "kind": "navidrome", "url": "http://nd:4533", "username": "lu", "secret": "S3cretValue",
            "destinations": ["flac"], **over}
    r = client.post("/api/media-servers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_crud_secret_is_write_only(client):
    s = add_server(client)
    assert s["has_secret"] is True and "secret" not in s and "S3cretValue" not in json.dumps(s)
    assert "S3cretValue" not in json.dumps(client.get("/api/media-servers").json())
    # update without a secret keeps it; an empty one clears it
    body = {"name": "Navi", "kind": "navidrome", "url": "http://nd:4533", "username": "lu", "destinations": ["flac", "mp3"]}
    r = client.put(f"/api/media-servers/{s['id']}", json=body).json()
    assert r["has_secret"] is True and r["destinations"] == ["flac", "mp3"]
    with Session(client.app.state.engine) as sess:
        assert sess.get(MediaServer, s["id"]).config["secret"] == "S3cretValue"
    r = client.put(f"/api/media-servers/{s['id']}", json={**body, "secret": ""})
    assert r.status_code == 400  # a server cannot be left without credentials
    assert client.post("/api/media-servers", json={**body, "secret": "x"}).status_code == 409  # same name
    bad = [{**body, "name": "b", "secret": "x", "url": "ftp://x"}, {**body, "name": "c", "secret": "x", "timeout": 0},
           {**body, "name": "d", "secret": "x", "destinations": ["nope"]},
           {**body, "name": "e", "secret": "x", "path_map": [{"from": "x", "to": "/y"}]},
           {"name": "p", "kind": "plex", "url": "http://p", "secret": "t", "sections": []}]
    assert [client.post("/api/media-servers", json=b).status_code for b in bad] == [400] * 5
    assert client.delete(f"/api/media-servers/{s['id']}").status_code == 204
    assert client.delete(f"/api/media-servers/{s['id']}").status_code == 404


def test_secrets_not_exported_unless_asked_and_import_keeps_them(client):
    s = add_server(client, path_map=[{"from": "/music", "to": "/data"}], timeout=7)
    doc = client.get("/api/settings/file").json()
    assert "S3cretValue" not in json.dumps(doc)
    entry = doc["media_servers"][0]
    assert "secret" not in entry and entry["path_map"] == [{"from": "/music", "to": "/data"}] and entry["timeout"] == 7
    full = client.get("/api/settings/file?include_secrets=true").json()
    assert full["media_servers"][0]["secret"] == "S3cretValue"
    # importing the secret-less file over the existing server keeps the stored secret
    entry["url"] = "http://nd:4533/music"
    doc["media_servers"] = [entry]
    r = client.post("/api/settings/file/import", json={"mode": "merge", "document": doc})
    assert r.status_code == 200, r.text
    with Session(client.app.state.engine) as sess:
        row = sess.exec(select(MediaServer)).one()
        assert row.config["secret"] == "S3cretValue" and row.config["url"] == "http://nd:4533/music"
    # ... and a new server from such a file starts disabled
    entry2 = {**entry, "name": "Nuovo"}
    r = client.post("/api/settings/file/import", json={"mode": "merge", "document": {**doc, "media_servers": [entry2]}})
    assert r.status_code == 200
    new = next(x for x in client.get("/api/media-servers").json()["servers"] if x["name"] == "Nuovo")
    assert new["enabled"] is False and new["has_secret"] is False
    assert s["id"]


def test_prova_endpoint(client, fake):
    s = add_server(client)
    r = client.post(f"/api/media-servers/{s['id']}/test").json()
    assert r["ok"] is True and "startScan" not in fake.calls[-1].url and "ping.view" in fake.calls[-1].url
    assert r["server"]["last"]["ok"] is True
    fake.status, fake.body = 401, b""
    r = client.post(f"/api/media-servers/{s['id']}/test").json()
    assert r["ok"] is False and "credenziali" in r["message"] and r["server"]["last"]["ok"] is False
    assert client.post("/api/media-servers/999/test").status_code == 404
    p = add_server(client, name="Plex", kind="plex", url="http://p:32400", secret="t", sections=["1", "9"])
    fake.status = 200
    fake.body = json.dumps({"MediaContainer": {"Directory": [{"key": "1"}, {"key": "2"}]}}).encode()
    r = client.post(f"/api/media-servers/{p['id']}/test").json()
    assert r["ok"] is False and "9" in r["message"]


# ------------------------------------------------------------------ media servers: after the export


def finish_scans(client: TestClient) -> None:
    # The exporter dispatches scans after committing the completed run.
    wait_until(lambda: not client.app.state.exporter.is_running(), what="export finalization")
    client.app.state.media_servers.wait(20)


def run_with_servers(client, library, dests=("flac",), album="Blue"):
    from test_export_opus_aac_playlists import album_id

    pl = plan(client, dests, [album_id(client, album)])
    return run_export(client, pl)


def test_scan_runs_after_export_with_mapped_paths(client, library, settings, fake):
    prof = get_std(client)
    add_server(client, name="Jelly", kind="jellyfin", url="http://jf:8096", secret="KEY",
               path_map=[{"from": str(settings.export_flac), "to": "/media/flac"}])
    add_server(client, name="Navi")
    open_ws_library(client)
    run = run_with_servers(client, library)
    assert run["status"] == "done" and prof
    finish_scans(client)
    by_host = {urlsplit(c.url).netloc: c for c in fake.calls}
    jf = by_host["jf:8096"]
    assert jf.url.endswith("/Library/Media/Updated")
    paths = [u["Path"] for u in json.loads(jf.body)["Updates"]]
    assert paths == ["/media/flac/Rina/Blue"]
    assert "nd:4533" in by_host
    rep = client.get(f"/api/export/runs/{run['id']}").json()["media_servers"]
    assert {s["name"]: s["ok"] for s in rep["servers"]} == {"Jelly": True, "Navi": True}


def test_destination_filter(client, library, fake):
    put_lite(client)  # (profile saved: extras off)
    add_server(client, name="OnlyMp3", destinations=["mp3"])
    add_server(client, name="OnlyFlac", kind="jellyfin", url="http://jf:8096", secret="K", destinations=["flac"])
    add_server(client, name="Off", kind="jellyfin", url="http://off:8096", secret="K", enabled=False)
    open_ws_library(client)
    run_with_servers(client, library, ("flac",))
    finish_scans(client)
    assert {urlsplit(c.url).netloc for c in fake.calls} == {"jf:8096"}
    fake.calls.clear()
    run_with_servers(client, library, ("mp3",), "Blue")
    finish_scans(client)
    assert {urlsplit(c.url).netloc for c in fake.calls} == {"nd:4533"}


def test_nothing_written_no_scan(client, library, fake):
    add_server(client)
    open_ws_library(client)
    from test_export_opus_aac_playlists import album_id

    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    run_export(client, pl)
    finish_scans(client)
    fake.calls.clear()
    pl = plan(client, ("flac",), [album_id(client, "Blue")])
    run_export(client, pl, conflict="skip")  # everything already there: skipped, nothing written
    finish_scans(client)
    assert fake.calls == []


def test_error_becomes_report_warning_and_notification(client, library, fake):
    sent: list[tuple[str, str]] = []
    client.app.state.notifier.sender = lambda kind, cfg, msg, version: sent.append((msg.event, msg.body))
    r = client.post("/api/notifications", json={
        "name": "n", "kind": "webhook", "url": "http://127.0.0.1:9/h", "events": ["media_server_failed"]})
    assert r.status_code == 201, r.text
    assert "media_server_failed" in client.get("/api/notifications").json()["events"]
    add_server(client)
    fake.status = 401
    open_ws_library(client)
    run = run_with_servers(client, library)
    assert run["status"] == "done" and run["totals"]["error"] == 0  # the export is not affected
    finish_scans(client)
    client.app.state.notifier.wait()
    rep = client.get(f"/api/export/runs/{run['id']}").json()["media_servers"]
    assert rep["servers"][0]["ok"] is False and "credenziali" in rep["servers"][0]["message"]
    assert len(sent) == 1 and sent[0][0] == "media_server_failed" and "Navi" in txt(sent[0][1])
    row = client.get("/api/media-servers").json()["servers"][0]
    assert row["last"]["ok"] is False


def test_export_completes_even_if_the_server_hangs(client, library, fake):
    add_server(client)
    fake.gate = threading.Event()
    open_ws_library(client)
    t0 = time.time()
    run = run_with_servers(client, library)
    assert run["status"] == "done" and time.time() - t0 < 20
    assert fake.entered.wait(10)  # the scan did start, and it is still blocked
    assert client.get(f"/api/export/runs/{run['id']}").json()["media_servers"] is None
    fake.gate.set()
    finish_scans(client)
    rep = client.get(f"/api/export/runs/{run['id']}").json()["media_servers"]
    assert rep["servers"][0]["ok"] is True


def test_real_http_timeout_does_not_block(client, library):
    """A real socket that accepts and never answers: the export is done long before the timeout."""
    import socket

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    try:
        add_server(client, url=f"http://127.0.0.1:{port}", timeout=1)
        open_ws_library(client)
        t0 = time.time()
        run = run_with_servers(client, library)
        assert run["status"] == "done"
        done_at = time.time() - t0
        finish_scans(client)
        rep = client.get(f"/api/export/runs/{run['id']}").json()["media_servers"]
        assert rep["servers"][0]["ok"] is False and done_at < 15
    finally:
        srv.close()


def test_album_folders_helper():
    from flacflow.core.export.runner import album_folders

    def it(dest, album, path):
        return ExportItem(run_id=1, album_id=album, destination=dest, path=path, base_path="/b/" + dest, kind="track")

    out = album_folders([
        it("flac", 1, "A/Night/Disc 1/01.flac"), it("flac", 1, "A/Night/Disc 2/01.flac"),
        it("flac", 2, "B/Blue/01.flac"), it("mp3", 1, "A/Night/01.mp3"),
    ])
    assert out == {"flac": ["/b/flac/A/Night", "/b/flac/B/Blue"], "mp3": ["/b/mp3/A/Night"]}


# ------------------------------------------------------------------ base path rules


def test_default_base_sibling_with_a_single_root(settings, tmp_path):
    assert settings.default_base("flac_lite") == tmp_path / "export" / "flac_lite"


def test_stock_roots_have_no_default_and_ask_for_a_folder(tmp_path):
    st = Settings(source=tmp_path / "s", export_flac=tmp_path / "e" / "flac", export_mp3=tmp_path / "e" / "mp3",
                  config=tmp_path / "c")
    (tmp_path / "s").mkdir()
    assert st.lite_default_base() is None  # <root>/flac_lite would sit inside the FLAC library
    with TestClient(create_app(st)) as c:
        prof = get_std(c)
        assert prof["flac_lite"]["base_path"] == "" and c.get("/api/settings/export").json()["default_bases"]["flac_lite"] == ""
        # off and without a folder: the profile still saves
        assert c.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof)).status_code == 200
        # on and without one: a clear error
        r = c.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof, enabled=True))
        assert r.status_code == 400 and r.json()["detail"] == "Scegli una cartella base per FLAC ridotto"


def test_phone_default_is_a_sibling_never_inside_mp3(settings, tmp_path):
    assert settings.phone_default_base() == tmp_path / "export" / "phone"
    assert settings.default_base("opus") == tmp_path / "export" / "phone"
    st = Settings(source=tmp_path / "s", export_flac=tmp_path / "e" / "flac", export_mp3=tmp_path / "e" / "mp3", config=tmp_path / "c")
    assert st.phone_default_base() is None  # stock roots: <root>/phone would sit inside the FLAC or MP3 library


def test_nested_base_paths_are_rejected(client, settings):
    prof = get_std(client)
    inside_flac = str(settings.export_flac / "lite")
    r = client.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof, enabled=True, base_path=inside_flac))
    assert r.status_code == 400 and "dentro la cartella base" in r.json()["detail"]
    # containing another destination is just as wrong
    r = client.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof, enabled=True, base_path=str(settings.export_flac.parent)))
    assert r.status_code == 400
    # off: nothing to check; equal to the FLAC base (shared destination): allowed as before
    assert client.put(f"/api/export-profiles/{prof['id']}", json=prof_body(prof, base_path=inside_flac)).status_code == 200
    assert client.put(f"/api/export-profiles/{prof['id']}",
                      json=prof_body(prof, enabled=True, base_path=str(settings.export_flac))).status_code == 200


def test_plan_rejects_nested_bases(client, hi_source, settings):
    prof = put_lite(client, enabled=True)
    open_hi(client)
    with Session(client.app.state.engine) as s:  # a profile saved before the rule existed
        row = s.get(ExportProfile, prof["id"])
        row.flac_lite = {**row.flac_lite, "base_path": str(settings.export_flac / "lite")}
        s.add(row)
        s.commit()
    r = client.post("/api/export/plan", json={"profile_id": prof["id"], "destinations": ["flac", "flac_lite"]})
    assert r.status_code == 200 and not r.json()["ok"]
    assert any("dentro la cartella base" in e for e in r.json()["errors"])


def test_reduced_flac_preview(client, hi_source):
    profile = put_lite(client, enabled=True)
    open_hi(client)
    pl = plan(client, ("flac_lite",), profile=profile)
    body = {k: pl[k] for k in ("profile_id", "destinations", "album_ids", "token")}
    for row in pl["items"]:
        response = client.post("/api/export/plan/audio", json={
            **body, "track_id": row["track_id"], "destination": "flac_lite",
        })
        if row["src_rel"].endswith("03.flac"):
            assert response.status_code == 204
        else:
            assert response.status_code == 200 and response.content.startswith(b"fLaC")
