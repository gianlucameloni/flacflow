from __future__ import annotations

import errno
import hashlib
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
from conftest import hash_tree, jpeg_bytes, wait_loaded, wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp3 import MP3, BitrateMode
from PIL import Image
from sqlmodel import Session

from flacflow.core.export import flac_writer, planner, runner
from flacflow.core.export.flac_writer import PictureSpec, write_flac
from flacflow.core.export.id3 import build_id3
from flacflow.core.export.images import CoverOptions, prepare
from flacflow.core.export.mp3_encoder import ProcessRegistry, target_sample_rate, write_mp3
from flacflow.core.export.profiles import (
    EncoderProfileIn,
    lame_args,
    set_setting,
    validate_replacements,
)
from flacflow.core.template import SanitizeConfig, TemplateContext
from flacflow.db.models import EncoderProfile
from flacflow.main import create_app


def open_ws(client: TestClient) -> None:
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    wait_loaded(client)


def account_for_versions(client: TestClient, keep: int | None = None) -> None:
    data = client.get("/api/workspace/versions").json()
    for group in data["groups"]:
        choice = {"action": "distinct"} if keep is None else {"action": "choose", "album_id": keep}
        response = client.post("/api/workspace/versions", json={
            "workspace_id": data["workspace_id"], "token": group["token"], **choice,
        })
        assert response.status_code == 204, response.text


def std_profile(client: TestClient) -> dict:
    """The seeded profile with the extra files switched off (they have their own tests)."""
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    if prof["flac"]["extra_files"]:
        body = {"name": prof["name"], "flac": {**prof["flac"], "extra_files": False}, "mp3": prof["mp3"]}
        r = client.put(f"/api/export-profiles/{prof['id']}", json=body)
        if r.status_code == 200:  # (a deliberately invalid base path cannot be saved: leave it)
            prof = r.json()
    return prof


def plan(client: TestClient, dests=("flac", "mp3"), album_ids=None, profile=None, *, raw=False) -> dict:
    p = profile or std_profile(client)
    r = client.post(
        "/api/export/plan",
        json={"profile_id": p["id"], "destinations": list(dests), "album_ids": album_ids},
    )
    assert r.status_code == 200, r.text
    return r.json(raw=raw)


def run_export(client: TestClient, pl: dict, conflict=None, wait=True, **extra) -> dict:
    body = {
        "profile_id": pl["profile_id"],
        "destinations": pl["destinations"],
        "album_ids": pl["album_ids"],
        "token": pl["token"],
        "conflict": conflict,
        **extra,
    }
    r = client.post("/api/export/runs", json=body)
    assert r.status_code == 202, r.text
    run = r.json()
    return wait_run(client, run["id"]) if wait else run


def wait_run(client: TestClient, run_id: int, timeout: float = 60) -> dict:
    def done():
        run = client.get(f"/api/export/runs/{run_id}").json()
        return run if run["status"] != "running" else None

    return wait_until(done, timeout, what=f"export run {run_id}")


def paths(pl: dict, dest: str) -> list[str]:
    return sorted(i["path"] for i in pl["items"] if i["destination"] == dest)


def pcm_md5(path: Path) -> str:
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-f", "s32le", "-"],
        capture_output=True, check=True,
    ).stdout
    return hashlib.md5(out).hexdigest()


# ------------------------------------------------------------------ profiles / settings


def test_seeds_and_profile_crud(client):
    enc = client.get("/api/encoder-profiles").json()
    assert [e["name"] for e in enc] == ["V0 (default)", "CBR 320"]
    v0 = enc[0]
    assert (v0["mode"], v0["vbr_quality"], v0["min_bitrate"], v0["max_bitrate"]) == ("vbr", 0, 64, 320)
    assert v0["crc"] is False and v0["id3_version"] == "2.4" and v0["id3v1"] is False
    assert lame_args(EncoderProfileIn(**{k: v for k, v in v0.items() if k != "id"})) == [
        "-V", "0", "-b", "64", "-B", "320",
    ]
    std = std_profile(client)
    assert std["flac"]["cover_mode"] == "source" and std["mp3"]["cover_mode"] == "source"
    assert std["mp3"]["cover_max_px"] == 1000 and std["mp3"]["jpeg_quality"] == 90
    assert std["mp3"]["cover_jpg"] is False and std["mp3"]["encoder_profile_id"] == v0["id"]
    # validation
    bad = {**std, "name": "X", "flac": {**std["flac"], "template": "{album"}}
    assert client.post("/api/export-profiles", json=bad).status_code == 422
    assert client.post("/api/encoder-profiles", json={"name": "b", "mode": "cbr", "bitrate": 321}).status_code == 422
    # duplicate name, in-use deletion
    assert client.post("/api/export-profiles", json={**std, "name": "Standard"}).status_code == 409
    assert client.delete(f"/api/encoder-profiles/{v0['id']}").status_code == 409
    copy = client.post(f"/api/export-profiles/{std['id']}/duplicate").json()
    assert copy["name"] == "Standard (copia)"
    assert client.delete(f"/api/export-profiles/{copy['id']}").status_code == 200


def test_settings_replacements(client):
    s = client.get("/api/settings/export").json()
    defaults = dict(zip('/\\:*?"<>|', "／＼：＊？＂＜＞｜", strict=True))
    assert s["replacements"] == s["default_replacements"] == defaults
    assert "processed_dir" not in s
    legacy = {key: "" for key in defaults} | {":": " -", "/": "-", "\\": "-"}
    client.put("/api/settings/export", json={"replacements": legacy}).raise_for_status()
    saved = client.get("/api/settings/export").json()
    assert saved["replacements"] == legacy and saved["default_replacements"] == defaults
    r = client.put("/api/settings/export", json={"replacements": {":": "_", "é": "e"}}).json()
    assert r["replacements"][":"] == "_" and r["replacements"]["é"] == "e" and "|" in r["replacements"]
    assert client.put("/api/settings/export", json={"replacements": {":": "/"}}).status_code == 400
    assert validate_replacements({"a": "b"})["a"] == "b"


# ------------------------------------------------------------------ planner


def test_plan_paths_per_template(client, library):
    open_ws(client)
    pl = plan(client)
    assert pl["ok"], pl["errors"]
    flac = paths(pl, "flac")
    assert "Yuki/Night/Disc 1/01. T11.flac" in flac and "Yuki/Night/Disc 2/02. T22.flac" in flac
    assert "Quartet/Live/Disc 2/03. x23.flac" in flac
    assert "Rina/Blue/01. E=mc2.flac" in flac  # single disc: no "Disc N"
    assert paths(pl, "mp3")[0].endswith(".mp3")
    assert pl["existing_count"] == 0 and pl["token"]


def test_plan_collisions_case_insensitive(client, library):
    open_ws(client)
    prof = std_profile(client)
    tpl = {**prof["flac"], "template": "{album}/{title}"}
    r = client.post("/api/export-profiles", json={**prof, "name": "Flat", "flac": tpl})
    flat = r.json()
    albums = client.get("/api/albums").json()
    night = next(a for a in albums if a["name"] == "Night")
    tracks = client.get(f"/api/albums/{night['id']}/tracks").json()["tracks"]
    a, b = tracks[0]["id"], tracks[1]["id"]
    client.patch("/api/tracks/tags", json={"track_ids": [a], "ops": [{"op": "set", "key": "TITLE", "values": ["Same"]}]})
    client.patch("/api/tracks/tags", json={"track_ids": [b], "ops": [{"op": "set", "key": "TITLE", "values": ["SAME"]}]})
    pl = plan(client, ("flac",), [night["id"]], profile=flat)
    bad = [i for i in pl["items"] if i["errors"]]
    assert {i["track_id"] for i in bad} == {a, b}
    assert not pl["ok"]
    r = client.post("/api/export/runs", json={"profile_id": flat["id"], "destinations": ["flac"],
                                               "album_ids": [night["id"]], "token": pl["token"]})
    assert r.status_code == 400


def test_plan_nfd_tags_give_nfc_paths_and_nfd_nfc_collide(client, library):
    import unicodedata

    open_ws(client)
    prof = std_profile(client)
    flat = client.post(
        "/api/export-profiles", json={**prof, "name": "Flat", "flac": {**prof["flac"], "template": "{album}/{title}"}}
    ).json()
    night = next(a for a in client.get("/api/albums").json() if a["name"] == "Night")
    a, b = (t["id"] for t in client.get(f"/api/albums/{night['id']}/tracks").json()["tracks"][:2])
    nfd = unicodedata.normalize("NFD", "Étude")
    for tid, title in ((a, nfd), (b, "éTUDE")):
        client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "set", "key": "TITLE", "values": [title]}]})
    pl = plan(client, ("flac",), [night["id"]], profile=flat)
    paths = {i["track_id"]: i["path"] for i in pl["items"]}
    assert all(unicodedata.is_normalized("NFC", p) for p in paths.values())
    assert paths[a].endswith("Étude.flac")
    assert {i["track_id"] for i in pl["items"] if i["errors"]} == {a, b}  # NFD + case-folded duplicate


@pytest.fixture
def editions(settings, make_flac, client):
    client.put("/api/settings/export", json={"replacements": {"?": ""}}).raise_for_status()
    for folder, album, title, disc in (
        ("Original", "Édition?", "Opening", 1),
        ("Remaster", "e\u0301DITION", "Bonus track", 2),
    ):
        make_flac(settings.source / "Acquisti" / folder / "01.flac", [
            ("ARTIST", folder), ("ALBUMARTIST", "Various Artists"), ("COMPILATION", "1"),
            ("ALBUM", album), ("TITLE", title), ("TRACKNUMBER", "1"),
            ("DISCNUMBER", str(disc)), ("DISCTOTAL", "2"),
        ])


def test_plan_blocks_normalized_album_folder_even_with_distinct_disc_paths(client, editions, settings):
    open_ws(client)
    account_for_versions(client)
    profile = std_profile(client)
    request = {"profile_id": profile["id"], "destinations": ["flac"]}
    response = client.post("/api/export/plan", json=request, headers={"X-FlacFlow-Lang": "en"})
    assert response.status_code == 200, response.text
    pl = response.json(raw=True)
    assert not pl["ok"] and pl["error_count"] == 1
    assert paths(pl, "flac") == [
        "Various Artists/Édition/Disc 1/01. Opening.flac",
        "Various Artists/Édition/Disc 2/01. Bonus track.flac",
    ]
    assert all(not item["errors"] for item in pl["items"])
    (error,) = pl["errors"]
    assert error["code"] == "plan.shared_album_folder"
    assert error["params"]["path"] == str(settings.export_flac.resolve() / "Various Artists/Édition")
    assert "Acquisti/Original" in error["params"]["albums"]
    assert "Acquisti/Remaster" in error["params"]["albums"]
    assert "Use Folder name" in error["message"]
    r = client.post("/api/export/runs", json={**request, "token": pl["token"], "conflict": "overwrite"})
    assert r.status_code == 400
    assert not list(settings.export_flac.rglob("*.flac"))


@pytest.mark.parametrize("template", ["{album} - {title}", "{albumartist}/Mix/{album} - {title}"])
def test_plan_preserves_templates_with_shared_folders(client, editions, template):
    open_ws(client)
    account_for_versions(client)
    profile = std_profile(client)
    r = client.put(f"/api/export-profiles/{profile['id']}", json={
        **profile, "flac": {**profile["flac"], "template": template},
    })
    assert r.status_code == 200, r.text
    assert plan(client, ("flac",), profile=r.json())["ok"]


def test_plan_warns_about_audio_already_in_album_folder_from_separate_run(client, editions, settings):
    open_ws(client)
    account_for_versions(client)
    original, remaster = client.get("/api/albums").json()
    first = plan(client, ("flac",), [original["id"]])
    assert run_export(client, first)["status"] == "done"
    second = plan(client, ("flac",), [remaster["id"]], raw=True)
    assert second["ok"] and second["existing_count"] == 0
    (warning,) = [w for w in second["warnings"] if w["code"] == "plan.unplanned_folder_audio"]
    assert warning["params"] == {
        "path": str(settings.export_flac.resolve() / "Various Artists/Édition"),
        "file": "Disc 1/01. Opening.flac",
    }
    remake = plan(client, ("flac",), [original["id"]], raw=True)
    assert remake["existing_count"] == 1
    assert not any(w["code"] == "plan.unplanned_folder_audio" for w in remake["warnings"])
    assert run_export(client, remake, conflict="skip")["totals"]["skipped"] == 1


def test_plan_empty_vars_and_required(client, library):
    open_ws(client)
    albums = client.get("/api/albums").json()
    blue = next(a for a in albums if a["name"] == "Blue")
    tid = client.get(f"/api/albums/{blue['id']}/tracks").json()["tracks"][0]["id"]
    # missing title (required) -> error
    client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "remove", "key": "title"}]})
    pl = plan(client, ("flac",), [blue["id"]])
    assert any("{title}" in e for e in pl["items"][0]["errors"])
    # missing album -> empty segment -> error
    client.post("/api/workspace/undo")
    client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "remove", "key": "album"}]})
    pl = plan(client, ("flac",), [blue["id"]])
    assert any("vuoto" in e for e in pl["items"][0]["errors"])
    # missing disc/year (optional, conditional) -> fine
    client.post("/api/workspace/undo")
    assert plan(client, ("flac",), [blue["id"]])["ok"]


def test_plan_path_escape_via_tags(client, library, settings):
    open_ws(client)
    albums = client.get("/api/albums").json()
    blue = next(a for a in albums if a["name"] == "Blue")
    tid = client.get(f"/api/albums/{blue['id']}/tracks").json()["tracks"][0]["id"]
    for key, val in (("ALBUM", "../../etc"), ("ARTIST", ".."), ("TITLE", "/etc/passwd")):
        client.patch("/api/tracks/tags", json={"track_ids": [tid], "ops": [{"op": "set", "key": key, "values": [val]}]})
    pl = plan(client, ("flac", "mp3"), [blue["id"]])
    root = settings.export_flac.resolve()
    for i in pl["items"]:
        if i["path"]:
            assert ".." not in i["path"].split("/")
            assert not i["path"].startswith("/")
            assert (root / i["path"]).resolve().is_relative_to(root)
    # a hostile replacement table is caught by the planner itself
    cfg = SanitizeConfig(replacements={":": "/x"})
    ctx = TemplateContext(tags={"TITLE": ["a:b"], "TRACKNUMBER": ["1"]})
    path, errors, _ = planner.render_output("{title}", ctx, cfg, "flac")
    assert errors and errors[0]["code"] == "plan.invalid_segment"


def test_root_overlapping_source_is_blocked(tmp_path, make_flac, library):
    from flacflow.settings import Settings

    s = Settings(source=tmp_path / "source", export_flac=tmp_path / "source" / "out",
                 export_mp3=tmp_path / "mp3", config=tmp_path / "config")
    with TestClient(create_app(s)) as c:
        open_ws(c)
        pl = plan(c, ("flac",))
        assert not pl["ok"] and "sovrappone" in pl["errors"][0]


def test_source_changed_detected(client, library):
    open_ws(client)
    f = next(library.rglob("01 a.flac"))
    f.write_bytes(f.read_bytes() + b"\0")
    pl = plan(client, ("flac",))
    errs = [e for i in pl["items"] for e in i["errors"]]
    assert any("cambiato" in e for e in errs)
    f.unlink()
    pl = plan(client, ("flac",))
    assert any("disponibile" in e for i in pl["items"] for e in i["errors"])


# ------------------------------------------------------------------ runs end to end


def test_run_end_to_end_existing_skip_overwrite_stale(client, library, settings):
    open_ws(client)
    before = hash_tree(settings.source)
    pl = plan(client)
    run = run_export(client, pl)
    assert run["status"] == "done"
    # verification is on by default: every written file ends up verified
    assert run["totals"]["verified"] == pl["item_count"] and run["totals"]["error"] == 0
    assert run["totals"]["written"] == 0 and run["totals"]["verify_failed"] == 0
    flac = settings.export_flac / "Yuki/Night/Disc 1/01. T11.flac"
    mp3 = settings.export_mp3 / "Yuki/Night/Disc 1/01. T11.mp3"
    assert flac.is_file() and mp3.is_file()
    assert not list(settings.export_flac.rglob("*.flacflow-tmp-*"))
    assert not list(settings.export_mp3.rglob("*.flacflow-tmp-*"))
    assert hash_tree(settings.source) == before  # sources untouched
    # report persists across a restart
    with TestClient(create_app(settings)) as c2:
        again = c2.get(f"/api/export/runs/{run['id']}").json()
        assert again["totals"]["verified"] == run["totals"]["verified"]
        assert c2.get(f"/api/export/runs/{run['id']}/items?destination=mp3&limit=3").json()["total"] > 0

    # re-plan: everything exists
    pl2 = plan(client)
    assert pl2["existing_count"] == pl2["item_count"]
    r = client.post("/api/export/runs", json={"profile_id": pl2["profile_id"], "destinations": pl2["destinations"],
                                               "album_ids": pl2["album_ids"], "token": pl2["token"]})
    assert r.status_code == 400  # needs an explicit choice
    h = hashlib.sha256(flac.read_bytes()).hexdigest()
    skipped = run_export(client, pl2, "skip")
    assert skipped["totals"]["skipped"] == pl2["item_count"] and skipped["totals"]["written"] == 0
    assert hashlib.sha256(flac.read_bytes()).hexdigest() == h
    # overwrite rewrites; stale token is refused
    client.patch("/api/tracks/tags", json={"track_ids": [pl2["items"][0]["track_id"]],
                                           "ops": [{"op": "set", "key": "GENRE", "values": ["Jazz"]}]})
    stale = client.post("/api/export/runs", json={"profile_id": pl2["profile_id"], "destinations": pl2["destinations"],
                                                  "album_ids": pl2["album_ids"], "token": pl2["token"], "conflict": "overwrite"})
    assert stale.status_code == 409
    pl3 = plan(client)
    ow = run_export(client, pl3, "overwrite")
    assert ow["totals"]["verified"] == pl3["item_count"]
    cleanup = client.get(f"/api/export/runs/{ow['id']}/cleanup").json()
    assert cleanup["archive"]["album_ids"] and not cleanup["archive"]["unverified"]
    assert not any(row["kind"] == "output_unavailable" for row in cleanup["blocked"])
    tid = pl3["items"][0]["track_id"]
    item = next(i for i in pl3["items"] if i["track_id"] == tid and i["destination"] == "flac")
    assert FLAC(settings.export_flac / item["path"]).tags["GENRE"] == ["Jazz"]


def test_album_finishes_both_covers_before_next_album_with_one_worker(client, settings, make_flac, monkeypatch):
    settings.max_encoders = 1
    for album in ("Alpha", "Beta", "Gamma"):
        for n in range(1, 5):
            make_flac(
                settings.source / "Acquisti" / album / f"{n}.flac",
                [("ARTIST", album), ("ALBUM", album), ("TRACKNUMBER", str(n)), ("TITLE", str(n))],
                cover=jpeg_bytes(),
            )
    originals = hash_tree(settings.source)
    open_ws(client)
    prof = std_profile(client)
    profile = client.post("/api/export-profiles", json={
        "name": "Both covers", **{dest: {**prof[dest], "cover_jpg": True} for dest in ("flac", "mp3")},
    }).json()
    pl = plan(client, profile=profile)
    first = pl["items"][0]["album_id"]
    started = threading.Event()
    resume = threading.Event()
    original = runner.ExportManager._do

    def pause_second(self, run_id, job, cfg):
        if job.album_id != first and isinstance(job, runner.TrackJob):
            started.set()
            resume.wait(15)
        original(self, run_id, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_do", pause_second)
    run_id = run_export(client, pl, wait=False)["id"]
    try:
        assert started.wait(15)
        snap = client.get(f"/api/export/runs/{run_id}").json()
        assert snap["status"] == "running"
        album = next(a for a in snap["albums"] if a["album_id"] == first)
        assert album["done"] == album["total"] == album["verified"] == 10
        assert snap["by_kind"]["cover"]["verified"] == 2
    finally:
        resume.set()
        result = wait_run(client, run_id)
    assert result["totals"]["verified"] == result["totals"]["total"] == 30
    assert hash_tree(settings.source) == originals


def test_cover_jpg_option(client, library, settings):
    open_ws(client)
    prof = std_profile(client)
    on = {**prof, "name": "WithCover", "flac": {**prof["flac"], "cover_jpg": True}, "mp3": {**prof["mp3"], "cover_jpg": True, "cover_max_px": 500}}
    p = client.post("/api/export-profiles", json=on).json()
    pl = plan(client, profile=p)
    assert pl["ok"]
    assert {c["path"] for c in pl["covers"] if c["destination"] == "flac"} >= {"Yuki/Night/cover.jpg", "Rina/Blue/cover.jpg"}
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0
    assert (settings.export_flac / "Yuki/Night/cover.jpg").is_file()
    with Image.open(settings.export_flac / "Rina/Blue/cover.jpg") as im:
        assert im.format == "JPEG"
    # Live has no cover at all -> skipped, not an error
    assert not (settings.export_flac / "Quartet/Live/cover.jpg").exists()
    assert run["totals"]["skipped"] >= 2


def test_cancel_cleans_temp_files_and_reports(client, library, settings, monkeypatch):
    open_ws(client)
    started = []

    def slow_flac(src, dest, tags, pictures, cover, *, register_tmp, unregister_tmp, check_cancel, **_kw):
        tmp = flac_writer.tmp_path_for(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        register_tmp(tmp)
        tmp.write_bytes(b"partial")
        started.append(dest)
        for _ in range(200):
            check_cancel()
            time.sleep(0.02)
        unregister_tmp(tmp)

    monkeypatch.setattr(runner, "write_flac", slow_flac)
    pl = plan(client, ("flac",))
    run = run_export(client, pl, wait=False)
    end = time.time() + 10
    while not started and time.time() < end:
        time.sleep(0.02)
    assert client.post(f"/api/export/runs/{run['id']}/cancel").status_code == 200
    final = wait_run(client, run["id"])
    assert final["status"] == "cancelled"
    assert final["totals"]["cancelled"] > 0 and final["totals"]["pending"] == 0 and final["totals"]["running"] == 0
    assert not list(settings.export_flac.rglob("*.flacflow-tmp-*"))
    assert not list(settings.export_flac.rglob("*.flac"))
    # nothing counts as exported: cleanup is not allowed to pick those albums
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    assert pv["album_ids"] == []


def test_workspace_close_blocked_while_running(client, library, monkeypatch):
    open_ws(client)

    def slow(src, dest, tags, pictures, cover, *, register_tmp, unregister_tmp, check_cancel, **_kw):
        for _ in range(100):
            check_cancel()
            time.sleep(0.02)

    monkeypatch.setattr(runner, "write_flac", slow)
    run = run_export(client, plan(client, ("flac",)), wait=False)
    assert client.delete("/api/workspace").status_code == 409
    client.post(f"/api/export/runs/{run['id']}/cancel")
    wait_run(client, run["id"])
    assert client.delete("/api/workspace").status_code == 204


def test_recover_marks_running_as_interrupted_and_purges_tmp(settings, library):
    with TestClient(create_app(settings)) as c:
        open_ws(c)
        eng = c.app.state.engine
        from flacflow.db.models import ExportItem, ExportRun

        with Session(eng) as s:
            r = ExportRun(workspace_id=1, status="running")
            s.add(r)
            s.commit()
            s.add(ExportItem(run_id=r.id, destination="flac", status="running"))
            s.commit()
    stale = settings.export_flac / "A" / ".x.flac.flacflow-tmp-abc123456789"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"x")
    keep = settings.export_flac / "A" / "x.flac"
    keep.write_bytes(b"x")
    with TestClient(create_app(settings)) as c:
        runs = c.get("/api/export/runs").json()
        assert runs[0]["status"] == "interrupted"
        end = time.time() + 5
        while stale.exists() and time.time() < end:
            time.sleep(0.05)
        assert not stale.exists() and keep.exists()


# ------------------------------------------------------------------ writers


def tags_of(f: FLAC) -> dict:
    return {k: list(v) for k, v in f.tags.as_dict().items()} if f.tags else {}


def test_flac_writer_replaces_tags_and_pictures_keeps_audio(tmp_path, make_flac, base_flac):
    src = make_flac(
        tmp_path / "src" / "a.flac",
        [("ARTIST", "Old"), ("Old", "x"), ("TITLE", "t")],
        cover=jpeg_bytes((1, 2, 3)),
    )
    dest = tmp_path / "out" / "deep" / "a.flac"
    tags = {"Artist": ["A", "B"], "TITLE": ["New"], "Custom": ["1"]}
    pics = [PictureSpec(jpeg_bytes((9, 9, 9), (300, 200)), "image/jpeg", 3, "front"),
            PictureSpec(jpeg_bytes((5, 5, 5), (50, 50)), "image/jpeg", 4, "back")]
    write_flac(src, dest, tags, pics, CoverOptions("source"))
    out = FLAC(dest)
    got = [(k.upper(), v) for k, v in out.tags]
    assert got == [("ARTIST", "A"), ("ARTIST", "B"), ("TITLE", "New"), ("CUSTOM", "1")]
    assert [k for k, _ in out.tags] == ["Artist", "Artist", "TITLE", "Custom"]  # spelling kept
    assert [(p.type, p.desc, p.width, p.height) for p in out.pictures] == [(3, "front", 300, 200), (4, "back", 50, 50)]
    # audio identical, source untouched
    assert FLAC(src).info.md5_signature == out.info.md5_signature != 0
    assert pcm_md5(src) == pcm_md5(dest)
    if shutil.which("flac"):
        assert subprocess.run(["flac", "-t", "-s", str(dest)], capture_output=True).returncode == 0
    assert [p.name for p in dest.parent.iterdir()] == ["a.flac"]  # no temp left
    assert {k: v for k, v in FLAC(src).tags} .get("Old") == "x"
    # no tags / no pictures
    write_flac(src, tmp_path / "out" / "b.flac", {}, [], CoverOptions("source"))
    b = FLAC(tmp_path / "out" / "b.flac")
    assert not list(b.tags or []) and not b.pictures


def test_flac_writer_resizes_front_cover_only(tmp_path, make_flac):
    src = make_flac(tmp_path / "a.flac", [("TITLE", "t")])
    big = jpeg_bytes((10, 20, 30), (3000, 1500))
    small = jpeg_bytes((10, 20, 30), (400, 300))
    pics = [PictureSpec(big, "image/jpeg", 3, ""), PictureSpec(big, "image/jpeg", 4, ""),
            PictureSpec(small, "image/jpeg", 3, "")]
    write_flac(src, tmp_path / "o.flac", {}, pics, CoverOptions("max", 1000, 80))
    ps = FLAC(tmp_path / "o.flac").pictures
    assert (ps[0].width, ps[0].height) == (1000, 500)  # aspect kept
    assert (ps[1].width, ps[1].height) == (3000, 1500)  # non-front kept as is
    assert (ps[2].width, ps[2].height) == (400, 300) and ps[2].data == small  # never upscaled


def test_prepare_png_and_modes():
    buf = __import__("io").BytesIO()
    Image.new("RGBA", (2000, 2000), (1, 2, 3, 128)).save(buf, "PNG")
    out = prepare(buf.getvalue(), "image/png", CoverOptions("max", 500, 85))
    assert out.mime == "image/jpeg" and (out.width, out.height) == (500, 500)
    same = prepare(buf.getvalue(), "image/png", CoverOptions("source"))
    assert same.data == buf.getvalue()


def test_failed_write_leaves_no_temp(tmp_path, make_flac):
    src = tmp_path / "bad.flac"
    src.write_bytes(b"not flac")
    dest = tmp_path / "out" / "bad.flac"
    with pytest.raises(Exception):  # noqa: B017
        write_flac(src, dest, {}, [], CoverOptions("source"))
    assert list(dest.parent.iterdir()) == []


def test_target_sample_rate():
    assert [target_sample_rate(x) for x in (44100, 48000, 32000, 88200, 96000, 176400, 192000, 64000)] == [
        44100, 48000, 32000, 44100, 48000, 44100, 48000, 48000]


@pytest.fixture(scope="module")
def hires_flac(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("hires") / "hi.flac"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5:sample_rate=96000",
         "-ac", "2", "-sample_fmt", "s32", "-c:a", "flac", "-bits_per_raw_sample", "24", str(out)],
        check=True,
    )
    return out


def vbr_profile(**kw) -> EncoderProfile:
    return EncoderProfile(name="t", mode=kw.pop("mode", "vbr"), **kw)


def test_mp3_encoding_rates_vbr_and_id3(tmp_path, make_flac, hires_flac):
    assert FLAC(hires_flac).info.bits_per_sample == 24
    tags = {
        "TITLE": ["Song"], "ARTIST": ["A", "B"], "ALBUM": ["Alb"], "ALBUMARTIST": ["AA"],
        "DATE": ["2020-05-04"], "TRACKNUMBER": ["3"], "TRACKTOTAL": ["12"],
        "DISCNUMBER": ["1/2"], "GENRE": ["Jazz"], "COMMENT": ["hi"], "LYRICS": ["la"], "ISRC": ["X1"],
        "LABEL": ["Lab"], "ORGANIZATION": ["Org"], "COPYRIGHT": ["c"], "MOOD": ["calm"],
    }
    cover = prepare(jpeg_bytes((1, 2, 3), (800, 800)), "image/jpeg", CoverOptions("source"))
    out = tmp_path / "hi.mp3"
    write_mp3(hires_flac, out, tags, cover, vbr_profile(vbr_quality=0), 96000, 2)
    m = MP3(out)
    assert m.info.sample_rate == 48000 and m.info.channels == 2
    assert m.info.bitrate_mode == BitrateMode.VBR
    raw = out.read_bytes()
    assert raw[:3] == b"ID3" and raw[3] == 4  # ID3v2.4
    assert raw[-128:-125] != b"TAG"  # no ID3v1
    t = ID3(out)
    assert t["TIT2"].text == ["Song"] and t["TPE1"].text == ["A", "B"] and t["TPE2"].text == ["AA"]
    assert t["TRCK"].text == ["3/12"] and t["TPOS"].text == ["1/2"] and str(t["TDRC"].text[0]) == "2020-05-04"
    assert t["TCON"].text == ["Jazz"] and t["TPUB"].text == ["Lab"] and t["TSRC"].text == ["X1"]
    assert t["TXXX:MOOD"].text == ["calm"] and t["TXXX:ORGANIZATION"].text == ["Org"]
    assert t.getall("COMM")[0].text == ["hi"] and t.getall("USLT")[0].text == "la"
    apic = t.getall("APIC")[0]
    assert apic.type == 3 and apic.mime == "image/jpeg" and apic.data == cover.data

    # 44.1 kHz stays 44.1 kHz; CBR 320; v2.3 + id3v1
    src = make_flac(tmp_path / "s.flac", [("TITLE", "x")])
    out2 = tmp_path / "s.mp3"
    write_mp3(src, out2, {"TITLE": ["x", "y"], "TRACKNUMBER": ["1"]}, None,
              vbr_profile(mode="cbr", bitrate=320, id3_version="2.3", id3v1=True), 44100, 2)
    m2 = MP3(out2)
    assert m2.info.sample_rate == 44100 and abs(m2.info.bitrate - 320000) < 100
    assert m2.info.bitrate_mode == BitrateMode.CBR
    raw2 = out2.read_bytes()
    assert raw2[3] == 3 and raw2[-128:-125] == b"TAG"
    assert ID3(out2)["TIT2"].text == ["x/y"]


def test_id3_date_fallbacks_and_track_pairs():
    t = build_id3({"DATE": ["1999"], "TRACKNUMBER": ["3/12"], "DISCNUMBER": ["2"]}, None)
    assert str(t["TDRC"].text[0]) == "1999" and t["TRCK"].text == ["3/12"] and t["TPOS"].text == ["2"]
    t = build_id3({"DATE": ["May 1999"], "TRACKNUMBER": ["x"]}, None)
    assert str(t["TDRC"].text[0]) == "1999" and t["TXXX:DATE"].text == ["May 1999"] and t["TRCK"].text == ["x"]


def test_process_registry_kills():
    reg = ProcessRegistry()
    p = subprocess.Popen(["sleep", "30"])
    reg.add(p)
    reg.kill_all()
    assert p.wait(timeout=5) != 0


def test_mp3_cancel_removes_temp(tmp_path, make_flac):
    from flacflow.core.export.flac_writer import Cancelled

    src = make_flac(tmp_path / "s.flac", [("TITLE", "x")])
    dest = tmp_path / "o" / "s.mp3"

    def stop():
        raise Cancelled

    with pytest.raises(Cancelled):
        write_mp3(src, dest, {}, None, vbr_profile(), 44100, 2, check_cancel=stop)
    assert list(dest.parent.iterdir()) == []
    assert not dest.exists()


def test_set_setting_roundtrip(client):
    with Session(client.app.state.engine) as s:
        set_setting(s, "x", {"a": 1})
        from flacflow.core.export.profiles import get_setting

        assert get_setting(s, "x") == {"a": 1}


def test_cover_jpg_for_album_split_across_folders(client, library, settings):
    """An album whose tracks render to different folders gets a cover.jpg in each folder."""
    open_ws(client)
    albums = client.get("/api/albums").json()
    night = next(a for a in albums if a["folder_rel"].endswith("Night"))
    tracks = client.get(f"/api/albums/{night['id']}/tracks").json()["tracks"]
    r = client.post(
        "/api/tracks/edit",
        json={"items": [{"track_id": tracks[0]["id"], "ops": [{"op": "set", "key": "ARTIST", "values": ["Other"]}]}]},
    )
    assert r.status_code == 200, r.text
    prof = std_profile(client)
    on = {**prof, "name": "SplitCover", "flac": {**prof["flac"], "cover_jpg": True}}
    p = client.post("/api/export-profiles", json=on).json()
    pl = plan(client, dests=("flac",), album_ids=[night["id"]], profile=p)
    covers = [c for c in pl["covers"] if c["album_id"] == night["id"]]
    assert all(not c["errors"] for c in covers)
    # the rest of the album keeps its album-level cover; the split-off track gets one in its folder
    assert {c["path"] for c in covers} == {"Yuki/Night/cover.jpg", "Other/Night/Disc 1/cover.jpg"}


def test_compare_existing_tracks(client, library, settings):
    open_ws(client)
    run_export(client, plan(client))
    preview = plan(client)
    body = {key: preview[key] for key in ("profile_id", "destinations", "album_ids", "token")}
    url = "/api/export/plan/conflicts"
    assert client.post(url, json={**body, "token": "expired"}).status_code == 409
    def results():
        import json
        response = client.post(url, json=body)
        assert response.status_code == 200
        return [json.loads(line) for line in response.text.splitlines()]
    before = hash_tree(settings.export_flac)
    rows = results()
    assert {r["state"] for r in rows if r["destination"] == "flac"} == {"same"}
    assert {r["state"] for r in rows if r["destination"] == "mp3"} == {"unknown"}
    assert hash_tree(settings.export_flac) == before
    row = next(r for r in rows if r["destination"] == "flac")
    file = FLAC(settings.export_flac / row["path"])
    file["TITLE"] = ["Another title"]
    file.save()
    assert any(r["path"] == row["path"] and r["state"] == "different" for r in results())


def test_recover_partial_export(client, library, settings):
    from sqlmodel import select

    from flacflow.db.models import ExportRun

    open_ws(client)
    original = run_export(client, plan(client))
    with Session(client.app.state.engine) as session:
        run = session.exec(select(ExportRun).where(ExportRun.id == original["id"])).one()
        run.status = "interrupted"
        session.add(run)
        session.commit()
    lost = next(settings.export_mp3.rglob("*.mp3"))
    lost.unlink()
    preserved = hash_tree(settings.export_flac)
    url = f"/api/export/runs/{original['id']}/recovery"
    review = client.post(url)
    assert review.status_code == 200, review.text
    data = review.json()
    assert data["missing"] == {"mp3": 1}
    assert data["confirmed"] == original["totals"]["verified"] - 1
    assert data["conflicts"] == []
    lost.write_bytes(b"arrived")
    assert client.post("/api/export/runs", json=data["request"]).status_code == 409
    assert client.post(url).json()["conflicts"][0]["path"].endswith(lost.name)
    assert lost.read_bytes() == b"arrived"
    lost.unlink()
    resumed = client.post("/api/export/runs", json=client.post(url).json()["request"])
    assert resumed.status_code == 202, resumed.text
    final = wait_run(client, resumed.json()["id"])
    assert final["totals"]["verified"] == 1
    assert final["totals"]["skipped"] == data["confirmed"]
    assert hash_tree(settings.export_flac) == preserved


def test_retry_failed_export_only_rewrites_failed_file_and_deferred_sidecars(client, library, settings, monkeypatch):
    open_ws(client)
    profile = std_profile(client)
    profile["flac"] = {**profile["flac"], "manifest": True, "checksums": "ffp", "playlist": True}
    profile_url = f"/api/export-profiles/{profile['id']}"
    assert client.put(profile_url, json=profile).status_code == 200
    preview = plan(client, profile=profile)
    failed = next(i for i in preview["items"] if i["destination"] == "flac" and i["path"].startswith("Yuki/"))
    failed_path = settings.export_flac / failed["path"]
    export_track = runner.ExportManager._export_track
    attempts = []

    def fail_once(self, job, cfg):
        if job.path == failed["path"] and job.destination == failed["destination"]:
            attempts.append(job.path)
            if len(attempts) == 1:
                raise OSError(errno.EINVAL, "Invalid argument", str(job.dest.parent))
        return export_track(self, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_export_track", fail_once)
    original = run_export(client, preview, conflict="overwrite")
    assert original["can_retry_failed"]
    assert original["totals"]["error"] == 1
    assert original["errors"][0]["path"] == failed["path"]
    assert "Invalid argument" in original["errors"][0]["message"]
    assert not failed_path.exists()
    retry = f"/api/export/runs/{original['id']}/retry"

    # A recreated output remains protected, even if the original run used overwrite.
    failed_path.write_bytes(b"arrived")
    response = client.post(retry)
    assert response.status_code == 409
    assert response.json(raw=True)["detail"]["code"] == "export.retry_existing"
    assert failed_path.read_bytes() == b"arrived"
    failed_path.unlink()

    changed = {**profile, "flac": {**profile["flac"], "template": "Different/" + profile["flac"]["template"]}}
    assert client.put(profile_url, json=changed).status_code == 200
    response = client.post(retry)
    assert response.status_code == 409
    assert response.json(raw=True)["detail"]["code"] == "export.recovery_changed"
    assert client.put(profile_url, json=profile).status_code == 200

    # A missing output that succeeded in the original run is outside the retry.
    good = next(item for item in preview["items"] if item["destination"] == "mp3")
    unrelated = settings.export_mp3 / good["path"]
    saved_mp3 = unrelated.read_bytes()
    unrelated.unlink()
    before_flac = hash_tree(settings.export_flac)
    before_mp3 = hash_tree(settings.export_mp3)
    started = client.post(retry)
    assert started.status_code == 202, started.text
    final = wait_run(client, started.json()["id"])
    assert final["status"] == "done"
    assert final["policy"] == "skip"
    assert not final["can_retry_failed"]
    assert final["totals"]["verified"] == 4  # track, playlist, checksum and manifest
    after_flac = hash_tree(settings.export_flac)
    assert {name: after_flac[name] for name in before_flac} == before_flac
    assert hash_tree(settings.export_mp3) == before_mp3
    assert attempts == [failed["path"]] * 2
    assert failed_path.is_file()
    manifest_path = next(settings.export_flac / m["path"] for m in preview["manifests"]
                         if m["album_id"] == failed["album_id"])
    manifest = json.loads(manifest_path.read_text())
    assert any(entry["path"] == failed_path.relative_to(manifest_path.parent).as_posix()
               for entry in manifest["files"])
    cleanup = client.get(f"/api/export/runs/{final['id']}/cleanup?include_unverified=true").json()
    assert good["album_id"] not in cleanup["album_ids"]
    assert any(row["kind"] == "output_unavailable" and str(unrelated) in row["files"]
               for row in cleanup["blocked"])
    url = f"/api/export/runs/{final['id']}/cleanup"
    missing = client.get(url).json(raw=True)
    assert any(b["reason"]["code"] == "cleanup.output_missing" for b in missing["blocked"])
    assert good["album_id"] not in missing["archive"]["album_ids"]
    unrelated.write_bytes(b"changed")
    changed = client.get(url).json(raw=True)
    assert any(b["reason"]["code"] == "cleanup.output_changed" for b in changed["blocked"])
    assert good["album_id"] not in changed["archive"]["album_ids"]
    unrelated.write_bytes(saved_mp3)
    restored = client.get(url).json(raw=True)
    assert not restored["archive"]["unverified"]
    assert good["album_id"] in restored["archive"]["album_ids"]
    assert not any(b["kind"] == "output_unavailable" for b in restored["blocked"])
    assert client.post(retry).status_code == 409
    assert client.post(f"/api/export/runs/{final['id']}/retry").status_code == 409


def test_retry_keeps_track_that_failed_verification(client, library, settings, monkeypatch):
    open_ws(client)
    preview = plan(client, dests=("flac",))
    failed = preview["items"][0]
    verify_track = runner.ExportManager._verify_track

    def fail_verify(self, run_id, job, cfg, prepared):
        if job.path == failed["path"]:
            return "verify_failed", "test verification failure"
        return verify_track(self, run_id, job, cfg, prepared)

    monkeypatch.setattr(runner.ExportManager, "_verify_track", fail_verify)
    run = run_export(client, preview)
    assert run["can_retry_failed"]
    assert run["totals"]["verify_failed"] == 1
    output = settings.export_flac / failed["path"]
    before = hash_tree(settings.export_flac)
    response = client.post(f"/api/export/runs/{run['id']}/retry")
    assert response.status_code == 409
    assert response.json(raw=True)["detail"]["code"] == "export.retry_existing"
    assert output.is_file()
    assert hash_tree(settings.export_flac) == before


def test_overwrite_verifies_before_replacing(client, library, settings, monkeypatch):
    open_ws(client)
    preview = plan(client, dests=("flac",))
    output = settings.export_flac / preview["items"][0]["path"]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"keep")
    preview = plan(client, dests=("flac",))
    monkeypatch.setattr(runner.ExportManager, "_verify_track", lambda *_: ("verify_failed", "failed"))
    run = run_export(client, preview, conflict="overwrite")
    assert run["totals"]["verify_failed"] and output.read_bytes() == b"keep"
    assert not list(settings.export_flac.rglob(".fftmp-*"))


def test_skip_preserves_arrival_during_encoding(client, library, settings, monkeypatch):
    open_ws(client)
    preview = plan(client, dests=("flac",))
    output = settings.export_flac / preview["items"][0]["path"]
    original = runner.ExportManager._export_track

    def arrive(self, job, cfg):
        if job.dest == output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"arrived")
        return original(self, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_export_track", arrive)
    run = run_export(client, preview, conflict="skip")
    assert output.read_bytes() == b"arrived"
    assert run["totals"]["skipped"] == 1 and not run["totals"]["error"]


def test_exclusive_publication_without_hard_links(tmp_path, monkeypatch):
    import errno

    from flacflow.core.export import publication

    def unsupported(*args):
        raise OSError(errno.ENOTSUP, "no links")

    tmp, dest = tmp_path / "temporary", tmp_path / "destination"
    tmp.write_bytes(b"verified")
    monkeypatch.setattr(publication.os, "link", unsupported)
    token = publication.recovery_write.set(True)
    try:
        publication.publish(tmp, dest)
    finally:
        publication.recovery_write.reset(token)
    assert dest.read_bytes() == b"verified" and not tmp.exists()


def test_recovery_publish_preserves_concurrent_file(tmp_path):
    from flacflow.core.export.publication import publish, recovery_write
    tmp = tmp_path / "temporary"
    dest = tmp_path / "existing"
    tmp.write_bytes(b"ours")
    dest.write_bytes(b"concurrent")
    token = recovery_write.set(True)
    try:
        with pytest.raises(FileExistsError):
            publish(tmp, dest)
    finally:
        recovery_write.reset(token)
    assert dest.read_bytes() == b"concurrent"


def test_space_estimates_follow_conflict_policy(client, library, settings):
    open_ws(client)
    original = plan(client)
    for dest in original["destinations"]:
        sizes = original["space"][dest]
        assert sizes["skip"] == sizes["overwrite"]
        assert sizes["free_bytes"] > 0
        assert sizes["skip"]["estimated_bytes"] > 0
    run_export(client, original)
    after = plan(client)
    for dest in after["destinations"]:
        sizes = after["space"][dest]
        assert sizes["skip"] == dict(exact_bytes=0, estimated_bytes=0, estimated_files=0, unknown_files=0)
        assert sizes["overwrite"] == original["space"][dest]["overwrite"]


def test_path_rules_change_export_path_but_not_album_tag(client, settings, make_flac):
    make_flac(settings.source / "Acquisti" / "OST" / "01.flac", [
        ("ARTIST", "RADWIMPS"), ("ALBUMARTIST", "RADWIMPS"), ("DATE", "2017"),
        ("ALBUM", "Your Name."), ("TITLE", "Blue  Moon"), ("TRACKNUMBER", "1"),
    ])
    open_ws(client)
    before = plan(client, ("flac",))
    assert before["items"][0]["path"] == "RADWIMPS/[2017] Your Name/01. Blue Moon.flac"
    url = "/api/settings/export"
    assert client.put(url, json={"strip_trailing_dots": "no"}).status_code == 422
    assert client.put(url, json={"strip_trailing_dots": False, "collapse_spaces": False}).status_code == 200
    after = plan(client, ("flac",))
    expected = "RADWIMPS/[2017] Your Name./01. Blue  Moon.flac"
    assert after["items"][0]["path"] == expected
    assert run_export(client, after)["totals"]["verified"] == 1
    assert FLAC(settings.export_flac / expected)["ALBUM"] == ["Your Name."]


@pytest.mark.parametrize("changed", [True, False])
@pytest.mark.parametrize("verify", [True, False])
def test_overwrite_only_replaces_confirmed_versions(client, library, settings, monkeypatch, changed, verify):
    open_ws(client)
    prof = std_profile(client)
    prof["flac"]["verify"] = verify
    assert client.put(f"/api/export-profiles/{prof['id']}", json=prof).is_success
    preview = plan(client, ("flac",))
    existing, target = [settings.export_flac / i["path"] for i in preview["items"][:2]]
    for path in (existing, target):
        path.parent.mkdir(parents=True, exist_ok=True)
    existing.write_bytes(b"approved")
    if changed:
        target.write_bytes(b"old")
    preview = plan(client, ("flac",))
    original = runner.ExportManager._export_track

    def arrive(self, job, cfg):
        if job.path == preview["items"][1]["path"]:
            target.write_bytes(b"a different copy")
        return original(self, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_export_track", arrive)
    run = run_export(client, preview, conflict="overwrite")
    assert target.read_bytes() == b"a different copy"
    assert existing.read_bytes() != b"approved"
    assert run["totals"]["error"] == 1
    assert not list(settings.export_flac.rglob(".fftmp-*"))


def test_missing_original_metadata_reports_counts_without_tag_values_or_picture_bytes(tmp_path, make_flac):
    from flacflow.core.cleanup import _missing_original_metadata

    src = make_flac(tmp_path / "source.flac", [("Artist", "a"), ("ARTIST", "b"), ("LABEL", "c")], jpeg_bytes())
    dest = make_flac(tmp_path / "copy.flac", [("artist", "a")])
    assert _missing_original_metadata(src, dest) == {"tags": {"ARTIST": 1, "LABEL": 1}, "pictures": {"3": 1}}
    assert not _missing_original_metadata(src, src)


@pytest.mark.parametrize("verify_mp3", [True, False])
def test_cleanup_keeps_album_results_across_retries(client, library, settings, monkeypatch, verify_mp3):
    # A missing STREAMINFO MD5 is valid. Export verifies these files by other means.
    for path in library.rglob("*.flac"):
        with path.open("r+b") as stream:
            assert stream.read(4) == b"fLaC"
            stream.seek(26)
            stream.write(bytes(16))
    before = hash_tree(settings.source)
    open_ws(client)
    profile = std_profile(client)
    profile["mp3"]["verify"] = verify_mp3
    assert client.put(f"/api/export-profiles/{profile['id']}", json=profile).is_success
    preview = plan(client)
    export_track = runner.ExportManager._export_track
    failures = []

    def fail_twice(self, job, cfg):
        if job.destination == "mp3" and job.path.startswith("Rina/") and len(failures) < 2:
            failures.append(job.path)
            raise OSError("test failure")
        return export_track(self, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_export_track", fail_twice)
    run = run_export(client, preview)
    for _ in range(2):
        assert run["totals"]["error"] == 1
        started = client.post(f"/api/export/runs/{run['id']}/retry")
        run = wait_run(client, started.json()["id"])
    assert run["totals"]["skipped"] == 21
    assert run["totals"]["error"] == 0
    url = f"/api/export/runs/{run['id']}/cleanup"
    cleanup = client.get(url).json(raw=True)
    assert not cleanup["unverified"]
    assert not cleanup["blocked"]
    assert cleanup["has_flac"]
    assert len(cleanup["album_ids"]) == 3
    assert not cleanup["archive"]["unverified"]

    destination = "flac" if verify_mp3 else "mp3"
    reused = next(i for i in preview["items"] if i["destination"] == destination and i["path"].startswith("Yuki/"))
    (settings.default_base(destination) / reused["path"]).write_bytes(b"changed")
    changed = client.get(url).json(raw=True)
    assert reused["album_id"] not in changed["album_ids"]
    assert reused["album_id"] not in changed["archive"]["album_ids"]
    assert any(b["reason"]["code"] == "cleanup.output_changed" for b in changed["blocked"])
    assert hash_tree(settings.source) == before


@pytest.mark.parametrize("reduce_tags", [False, True])
def test_cleanup_after_retry_explains_reused_flacs_and_preserves_originals(client, library, settings, monkeypatch, reduce_tags):
    from sqlmodel import select

    from flacflow.db.models import ExportItem
    from flacflow.i18n import Msg

    for path in library.rglob("*.flac"):
        source = FLAC(path)
        source["TESTSOURCE"] = ["one", "two"]
        source.save()
    before = hash_tree(settings.source)
    open_ws(client)
    ids = [t["id"] for a in client.get("/api/albums").json()
           for t in client.get(f"/api/albums/{a['id']}/tracks").json()["tracks"]]
    assert client.patch("/api/tracks/tags", json={
        "track_ids": ids, "ops": [{"op": "set", "key": "TESTSOURCE", "values": ["one"] if reduce_tags else ["one", "two"]}],
    }).is_success
    export_track = runner.ExportManager._export_track
    errors = []

    def fail_twice(self, job, cfg):
        if job.destination == "mp3" and job.path.startswith("Yuki/") and len(errors) < 2:
            errors.append(job.path)
            raise OSError(errno.EINVAL, "Invalid argument")
        return export_track(self, job, cfg)

    monkeypatch.setattr(runner.ExportManager, "_export_track", fail_twice)
    original = run_export(client, plan(client), conflict="overwrite")
    assert original["totals"]["error"] == 2
    started = client.post(f"/api/export/runs/{original['id']}/retry")
    final = wait_run(client, started.json()["id"])
    assert final["totals"]["verified"] == 2
    assert final["totals"]["skipped"] == 20
    url = f"/api/export/runs/{final['id']}/cleanup"

    if not reduce_tags:
        assert not client.get(url).json(raw=True)["blocked"]
        assert hash_tree(settings.source) == before
        return

    def check(reason):
        preview = client.get(url).json(raw=True)
        assert not preview["delete_allowed"]
        assert len(preview["blocked"]) == 3
        for block in preview["blocked"]:
            assert block["export_verified"] is (reason == "cleanup.verified_metadata")
            assert [loss["path"] for loss in block["metadata_losses"]] == block["files"]
            assert all(loss["tags"]["TESTSOURCE"] == 1 for loss in block["metadata_losses"])
        assert {b["reason"]["code"] for b in preview["blocked"]} == {reason}
        assert hash_tree(settings.source) == before

    check("cleanup.verified_metadata")
    # A fresh export must protect the same partial tag loss as a retry.
    full = run_export(client, plan(client), conflict="overwrite")
    fresh = client.get(f"/api/export/runs/{full['id']}/cleanup").json(raw=True)
    assert not fresh["delete_allowed"]
    assert len(fresh["blocked"]) == 3
    assert all(b["reason"]["code"] == "cleanup.verified_metadata" for b in fresh["blocked"])
    # Earlier releases only recorded that the retry left the output alone.
    with Session(client.app.state.engine) as session:
        for code, reason in [("export.retry_untouched", "cleanup.reused_metadata"),
                             ("export.recovery_kept", "cleanup.reused_metadata"),
                             ("export.already_present", "cleanup.source_metadata")]:
            for row in session.exec(select(ExportItem).where(ExportItem.run_id == final["id"],
                                                            ExportItem.destination == "flac")):
                row.message = Msg(code)
            session.commit()
            check(reason)


def test_dots_only_title_preview_and_export(client, settings, make_flac):
    src = settings.source / "Acquisti" / "SABLE" / "01.flac"
    make_flac(src, [
        ("ARTIST", "Bon Iver"), ("ALBUMARTIST", "Bon Iver"), ("DATE", "2025"),
        ("ALBUM", "SABLE, fABLE"), ("TITLE", "..."), ("TRACKNUMBER", "01"), ("DISCNUMBER", "01"),
    ])
    original = src.read_bytes()
    open_ws(client)
    url = "/api/settings/export"
    assert client.put(url, json={"dots_only": "/"}).status_code == 400
    assert client.put(url, json={"dots_only": ""}).is_success
    blocked = plan(client, ("flac",), raw=True)["items"][0]
    assert blocked["disc_number"] == blocked["track_number"] == "01"
    assert blocked["errors"][0]["params"] == {"var": "title", "value": "..."}
    for replacement in ["·", "．"]:
        assert client.put(url, json={"dots_only": replacement}).is_success
        preview = plan(client, ("flac",))
        item = preview["items"][0]
        assert not item["errors"] and item["path"].endswith(f"01. {replacement * 3}.flac")
    assert run_export(client, preview)["totals"]["verified"] == 1
    assert FLAC(settings.export_flac / item["path"])["TITLE"] == ["..."]
    assert src.read_bytes() == original


def test_folder_cover_decision_depends_on_destinations(client, library):
    open_ws(client)
    standard = std_profile(client)
    body = {"name": "Folder artwork", "flac": {**standard["flac"], "cover_jpg": True}, "mp3": standard["mp3"]}
    prof = client.post("/api/export-profiles", json=body).json()
    single = plan(client, ("flac",), profile=prof, raw=True)
    assert not any(w["code"] == "plan.folder_cover" for w in single["warnings"])
    mixed = plan(client, profile=prof, raw=True)
    warning, = [w for w in mixed["warnings"] if w["code"] == "plan.folder_cover"]
    assert warning["params"]["album"] == "Blue"
    assert warning["params"]["album_id"] in mixed["album_ids"]


def test_read_failure_identifies_source_folder(client, library, settings):
    (settings.source / "Acquisti/Nested/Rina/Blue/04.flac").touch()
    open_ws(client)
    warnings = client.get("/api/workspace").json(raw=True)["warnings"]
    failed, = [w for w in warnings if w["code"] == "workspace.read_failed"]
    assert failed["params"]["name"] == "Acquisti/Nested/Rina/Blue/04.flac"
    assert failed["params"]["error"]


def test_edition_preserves_japanese_original_and_credit_boundaries(tmp_path, make_flac):
    src = make_flac(tmp_path / "source" / "night.flac", [("TITLE", "夜")])
    dest = tmp_path / "out" / "night.flac"
    tags = {"TITLE": ["Night"], "TITLE_ORIGINAL": ["夜"], "EDITION": ["Japanese Edition"],
            "MASTERINGENGINEER": ["Duo, Inc.", "山田"], "QOBUZ_TRACK_ID": ["367340011"]}
    write_flac(src, dest, tags, [], CoverOptions("source"))
    exported = FLAC(dest)
    for k, values in tags.items():
        assert exported[k] == values
    assert FLAC(src)["TITLE"] == ["夜"]
    frames = build_id3(tags, None)
    assert frames["TXXX:MASTERINGENGINEER"].text == ["Duo, Inc.", "山田"]
    assert frames["TXXX:TITLE_ORIGINAL"].text == ["夜"]
    assert frames["TIT2"].text == ["Night"]
    assert build_id3(tags, None, "2.3")["TXXX:MASTERINGENGINEER"].text == ["Duo, Inc./山田"]
