"""Extra files next to FLAC albums (DESIGN 13.7) and the provenance manifest (13.8)."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from conftest import jpeg_bytes, wait_loaded
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from sqlmodel import Session, select
from test_export import account_for_versions, open_ws, plan, run_export

from flacflow.core.export import runner
from flacflow.db.models import HistoryFile


def profile(client: TestClient, **flac) -> dict:
    """The seeded profile with the given FLAC options (pdf extras enabled explicitly, manifest off)."""
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    flac = {"extra_exts": ["pdf"], **flac}
    body = {"name": prof["name"], "flac": {**prof["flac"], **flac}, "mp3": prof["mp3"]}
    r = client.put(f"/api/export-profiles/{prof['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def go(client: TestClient, prof: dict, conflict=None, names=None, **extra) -> tuple[dict, dict]:
    ids = None
    if names:
        albums = {a["name"]: a["id"] for a in client.get("/api/albums").json()}
        ids = [albums[n] for n in names]
    pl = plan(client, ("flac",), ids, profile=prof)
    assert pl["ok"], pl
    return pl, run_export(client, pl, conflict=conflict, **extra)


def flac_root(settings) -> Path:
    return settings.export_flac


# ------------------------------------------------------------------ profile options


def test_defaults_and_validation(client):
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    assert prof["flac"]["extra_files"] is True
    assert prof["flac"]["extra_exts"] == []  # extras are opt-in (DESIGN 13.7)
    assert prof["flac"]["manifest"] is False
    assert "extra_files" not in prof["mp3"]
    body = {"name": "x", "flac": {**prof["flac"], "extra_exts": ["pdf", "exe"]}, "mp3": prof["mp3"]}
    assert client.put(f"/api/export-profiles/{prof['id']}", json=body).status_code == 422
    ok = profile(client, extra_exts=["PNG", ".jpeg", "pdf", "pdf"])
    assert ok["flac"]["extra_exts"] == ["pdf", "jpg", "png"]


def test_extras_off_by_default_and_missing_key(client, library, settings):
    from flacflow.core.export.profiles import FlacConfig

    assert FlacConfig().extra_exts == [] and FlacConfig().extra_ext_set() == set()
    assert FlacConfig(**{"template": "{title}"}).extra_ext_set() == set()  # key absent in the JSON
    open_ws(client)
    prof = next(p for p in client.get("/api/export-profiles").json() if p["name"] == "Standard")
    assert plan(client, ("flac",), None, profile=prof)["extras"] == []


def test_migration_0017_clears_extra_exts(tmp_path: Path):
    from alembic import command

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "m.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0016")
        conn.exec_driver_sql(
            "INSERT INTO exportprofile (id, name, position, flac, mp3, opus) VALUES "
            "(1, 'Old', 0, '{\"extra_exts\": [\"pdf\", \"cue\"], \"manifest\": true}', '{}', '{}'),"
            "(2, 'Empty', 1, '{}', '{}', '{}')"
        )
    run_migrations(engine, {})
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT flac FROM exportprofile ORDER BY id").fetchall()
    import json

    assert json.loads(rows[0][0]) == {"extra_exts": [], "manifest": True}
    assert json.loads(rows[1][0]) == {}
    engine.dispose()


# ------------------------------------------------------------------ extras


def test_extra_pdf_is_copied_verified_and_recorded(client, library, settings):
    open_ws(client)
    prof = profile(client)
    pl, run = go(client, prof, names=["Blue"])
    assert [e["path"] for e in pl["extras"]] == ["Rina/Blue/notes.pdf"]
    assert pl["extras"][0]["src_rel"] == "Acquisti/Nested/Rina/Blue/notes.pdf"
    out = flac_root(settings) / "Rina" / "Blue" / "notes.pdf"
    assert out.read_bytes() == b"%PDF"
    assert run["totals"]["error"] == 0 and run["totals"]["verified"] == run["totals"]["total"]
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    extra = next(i for i in items if i["kind"] == "extra")
    assert extra["status"] == "verified" and extra["path"] == "Rina/Blue/notes.pdf"
    with Session(client.app.state.engine) as s:
        h = s.exec(select(HistoryFile).where(HistoryFile.kind == "extra")).one()
        assert h.sha256 == sha(out) and h.size == 4 and h.album_folder_rel == "Acquisti/Nested/Rina/Blue"
        assert h.src_rel == "Acquisti/Nested/Rina/Blue/notes.pdf"
    # no temp files left behind
    assert not [p for p in flac_root(settings).rglob("*") if p.name.startswith(".fftmp")]


def test_extras_off_or_other_extensions(client, library, settings):
    open_ws(client)
    off = profile(client, extra_files=False)
    assert plan(client, ("flac",), None, profile=off)["extras"] == []
    only_txt = profile(client, extra_files=True, extra_exts=["txt"])
    assert plan(client, ("flac",), None, profile=only_txt)["extras"] == []
    (settings.source / "Acquisti/Nested/Rina/Blue/Info.TXT").write_text("hi")
    pl = plan(client, ("flac",), None, profile=only_txt)
    assert [e["path"] for e in pl["extras"]] == ["Rina/Blue/Info.TXT"]
    # mp3 never gets extras
    assert plan(client, ("mp3",), None, profile=only_txt)["extras"] == []


def test_disc_subfolders_keep_relative_paths(client, library, settings):
    live = settings.source / "Acquisti/Qobuz/Live"
    (live / "scan.pdf").write_bytes(b"A")
    (live / "CD1" / "booklet.pdf").write_bytes(b"B")
    (live / "CD2" / "booklet.pdf").write_bytes(b"C")
    (live / "CD2" / "notes.txt").write_bytes(b"ignored: txt not selected")
    (live / ".hidden.pdf").write_bytes(b"x")
    open_ws(client)
    prof = profile(client)
    pl, run = go(client, prof, names=["Live"])
    assert sorted(e["path"] for e in pl["extras"]) == [
        "Quartet/Live/CD1/booklet.pdf", "Quartet/Live/CD2/booklet.pdf", "Quartet/Live/scan.pdf",
    ]
    root = flac_root(settings) / "Quartet" / "Live"
    assert (root / "CD1" / "booklet.pdf").read_bytes() == b"B"
    assert (root / "CD2" / "booklet.pdf").read_bytes() == b"C"
    assert (root / "scan.pdf").read_bytes() == b"A"
    assert not (root / "CD2" / "notes.txt").exists()
    assert run["totals"]["error"] == 0


def test_zip_staging_source(client, settings, make_flac, tmp_path):
    z = settings.source / "Acquisti" / "Bandcamp" / "Yuki - Night.zip"
    z.parent.mkdir(parents=True)
    with zipfile.ZipFile(z, "w") as zf:
        for n in (1, 2):
            f = make_flac(tmp_path / "s" / f"{n}.flac", [
                ("ARTIST", "Yuki"), ("ALBUM", "Night"), ("TITLE", f"T{n}"), ("TRACKNUMBER", f"{n}/2")])
            zf.write(f, f"Night/{n:02d}.flac")
        zf.writestr("Night/Digital Booklet.pdf", b"%PDF-zip")
        zf.writestr("Night/CD1/extra.pdf", b"%PDF-cd1")
        zf.writestr("Night/notes.exe", b"nope")
    rel = "Acquisti/Bandcamp/Yuki - Night.zip"
    assert client.post("/api/workspace/open", json={"path": rel}).status_code == 202
    assert wait_loaded(client)["status"] == "loaded"
    prof = profile(client)
    pl, run = go(client, prof)
    assert sorted(e["path"] for e in pl["extras"]) == ["Yuki/Night/Digital Booklet.pdf"]
    assert (flac_root(settings) / "Yuki/Night/Digital Booklet.pdf").read_bytes() == b"%PDF-zip"
    assert run["totals"]["error"] == 0
    with Session(client.app.state.engine) as s:
        h = s.exec(select(HistoryFile).where(HistoryFile.kind == "extra")).one()
        assert h.src_rel == f"{rel}!Night/Digital Booklet.pdf"


def test_sanitized_names_and_collisions(client, library, settings):
    blue = settings.source / "Acquisti/Nested/Rina/Blue"
    (blue / "a:b.pdf").write_bytes(b"1")
    (blue / "q?.pdf").write_bytes(b"2")
    open_ws(client)
    prof = profile(client)
    pl = plan(client, ("flac",), None, profile=prof)
    assert sorted(e["path"] for e in pl["extras"]) == [
        "Rina/Blue/a：b.pdf", "Rina/Blue/notes.pdf", "Rina/Blue/q？.pdf",
    ]
    # two names that sanitize to the same file
    (blue / "a：b.pdf").write_bytes(b"3")
    pl = plan(client, ("flac",), None, profile=prof)
    assert not pl["ok"]
    bad = [e for e in pl["extras"] if e["errors"]]
    assert sorted(e["path"] for e in bad) == ["Rina/Blue/a：b.pdf", "Rina/Blue/a：b.pdf"]
    assert all("Stesso file" in e["errors"][0] for e in bad)


def test_two_albums_in_one_folder_collide(client, settings, make_flac):
    s = settings.source / "Acquisti"
    for folder in ("One", "Two"):
        make_flac(s / folder / "01.flac", [("ARTIST", "Z"), ("ALBUM", "Same"), ("TITLE", folder),
                                           ("TRACKNUMBER", "1" if folder == "One" else "2")])
        (s / folder / "booklet.pdf").write_bytes(b"x")
    open_ws(client)
    account_for_versions(client)
    pl = plan(client, ("flac",), None, profile=profile(client))
    assert not pl["ok"]
    assert all("Più album" in e["errors"][0] for e in pl["extras"])


def test_existing_file_policies(client, library, settings):
    open_ws(client)
    prof = profile(client)
    _pl, _run = go(client, prof, names=["Blue"])
    out = flac_root(settings) / "Rina" / "Blue" / "notes.pdf"
    out.write_bytes(b"EDITED")
    pl = plan(client, ("flac",), None, profile=prof)
    assert pl["extras"][0]["exists"] is True
    # skip keeps the existing file
    pl = plan(client, ("flac",), None, profile=prof)
    run = run_export(client, pl, conflict="skip")
    assert out.read_bytes() == b"EDITED"
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    assert next(i for i in items if i["kind"] == "extra")["status"] == "skipped"
    # overwrite replaces it
    pl = plan(client, ("flac",), None, profile=prof)
    run = run_export(client, pl, conflict="overwrite")
    assert out.read_bytes() == b"%PDF"
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    assert next(i for i in items if i["kind"] == "extra")["status"] == "verified"


def test_a_directory_in_the_way_is_an_error(client, library, settings):
    (flac_root(settings) / "Rina" / "Blue" / "notes.pdf").mkdir(parents=True)
    open_ws(client)
    pl = plan(client, ("flac",), None, profile=profile(client))
    assert not pl["ok"]
    assert "cartella" in pl["extras"][0]["errors"][0]


def test_cover_image_is_not_copied_twice(client, library, settings):
    blue = settings.source / "Acquisti/Nested/Rina/Blue"
    (blue / "back.jpg").write_bytes(jpeg_bytes((1, 2, 3)))
    (blue / "Scan.PNG").write_bytes(b"png")
    open_ws(client)
    prof = profile(client, extra_exts=["pdf", "jpg", "png"], cover_jpg=True)
    pl = plan(client, ("flac",), None, profile=prof)
    # cover.jpg (the folder cover) is produced by the cover option, so it is not an extra
    assert sorted(e["path"] for e in pl["extras"]) == [
        "Rina/Blue/Scan.PNG", "Rina/Blue/back.jpg", "Rina/Blue/notes.pdf",
    ]
    assert "Rina/Blue/cover.jpg" in [c["path"] for c in pl["covers"]]
    assert pl["ok"]
    # without the cover option the image is just a file next to the album
    prof = profile(client, extra_exts=["pdf", "jpg"], cover_jpg=False)
    pl = plan(client, ("flac",), None, profile=prof)
    assert "Rina/Blue/cover.jpg" in [e["path"] for e in pl["extras"]]


def test_verify_failure_is_reported(client, library, settings, monkeypatch):
    open_ws(client)
    prof = profile(client)
    pl = plan(client, ("flac",), None, profile=prof)
    real = runner.publish

    def evil(src, dst):  # noqa: ANN001
        real(src, dst)
        if str(dst).endswith(".pdf"):
            with open(dst, "ab") as f:
                f.write(b"garbage")

    monkeypatch.setattr(runner, "publish", evil)
    run = run_export(client, pl)
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    extra = next(i for i in items if i["kind"] == "extra")
    assert extra["status"] == "verify_failed"
    with Session(client.app.state.engine) as s:
        assert s.exec(select(HistoryFile).where(HistoryFile.kind == "extra")).first() is None


def test_source_changed_after_plan_is_refused(client, library, settings):
    open_ws(client)
    prof = profile(client)
    pl = plan(client, ("flac",), None, profile=prof)
    (settings.source / "Acquisti/Nested/Rina/Blue/notes.pdf").write_bytes(b"%PDF-changed")
    r = client.post("/api/export/runs", json={
        "profile_id": pl["profile_id"], "destinations": pl["destinations"],
        "album_ids": pl["album_ids"], "token": pl["token"]})
    assert r.status_code == 409


# ------------------------------------------------------------------ manifest


def read_manifest(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifest_content_matches_files(client, library, settings):
    open_ws(client)
    prof = profile(client, manifest=True, cover_jpg=True)
    pl, run = go(client, prof, names=["Blue"])
    assert [m["path"] for m in pl["manifests"]] == ["Rina/Blue/flacflow.json"]
    folder = flac_root(settings) / "Rina" / "Blue"
    mf = folder / "flacflow.json"
    raw = mf.read_text(encoding="utf-8")
    doc = json.loads(raw)
    assert list(doc)[:9] == ["format", "version", "flacflow_version", "exported_at", "provider",
                              "source", "profile", "album", "files"]
    assert doc["format"] == "flacflow-manifest" and doc["version"] == 1
    assert doc["flacflow_version"] == settings.version
    assert doc["profile"] == "Standard" and doc["provider"] is None
    assert doc["source"] == {"kind": "folder", "path": "Acquisti/Nested/Rina/Blue"}
    assert doc["album"] == {"artist": "Rina", "album": "Blue", "date": None, "discs": 1, "tracks": 1}
    assert "rules_applied" not in doc
    assert raw.endswith("}\n") and raw.startswith('{\n  "format"')
    files = {f["path"]: f for f in doc["files"]}
    assert sorted(files) == ["01. E=mc2.flac", "cover.jpg", "notes.pdf"]
    assert [f["path"] for f in doc["files"]] == sorted(files, key=str.casefold)
    for rel, f in files.items():
        p = folder / rel
        assert f["size"] == p.stat().st_size and f["sha256"] == sha(p)
    assert files["01. E=mc2.flac"]["kind"] == "track"
    assert files["01. E=mc2.flac"]["audio_md5"] == f"{FLAC(folder / '01. E=mc2.flac').info.md5_signature:032x}"
    assert files["cover.jpg"]["kind"] == "cover" and "audio_md5" not in files["cover.jpg"]
    assert files["notes.pdf"]["kind"] == "extra"
    # verified, recorded in the history, counted in the run
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    assert next(i for i in items if i["kind"] == "manifest")["status"] == "verified"
    with Session(client.app.state.engine) as s:
        h = s.exec(select(HistoryFile).where(HistoryFile.kind == "manifest")).one()
        assert h.sha256 == sha(mf) and h.size == mf.stat().st_size


def test_manifest_is_deterministic(client, library, settings):
    open_ws(client)
    prof = profile(client, manifest=True)
    go(client, prof, names=["Blue"])
    mf = flac_root(settings) / "Rina" / "Blue" / "flacflow.json"
    first = read_manifest(mf)
    go(client, prof, names=["Blue"], conflict="overwrite")
    second = read_manifest(mf)
    first.pop("exported_at"), second.pop("exported_at")
    assert first == second
    assert json.dumps(first) == json.dumps(second)


def test_manifest_rules_and_provider(client, library, settings):
    open_ws(client)
    assert client.post("/api/albums/assign-provider", json={"use_suggestions": True}).status_code == 200
    night = next(a for a in client.get("/api/albums").json() if a["name"] == "Night")
    prev = client.post("/api/pipeline/preview", json={"album_ids": [night["id"]]}).json()
    ap = client.post("/api/pipeline/apply", json={"album_ids": [night["id"]], "token": prev["token"]})
    assert ap.status_code == 200, ap.text
    prof = profile(client, manifest=True)
    go(client, prof, names=["Night"])
    docs = [read_manifest(p) for p in flac_root(settings).rglob("flacflow.json")]
    assert len(docs) == 1
    doc = docs[0]
    assert doc["provider"] == "OTOTOY"
    assert [(r["type"], r["label"]["code"]) for r in doc["rules_applied"]] == [("pipeline", "label.pipeline")]
    assert doc["album"]["discs"] == 2 and doc["album"]["tracks"] == 4
    assert len(doc["files"]) == 4


def test_manifest_zip_source(client, settings, make_flac, tmp_path):
    z = settings.source / "Acquisti" / "Yuki - Night.zip"
    z.parent.mkdir(parents=True)
    with zipfile.ZipFile(z, "w") as zf:
        f = make_flac(tmp_path / "a.flac", [("ARTIST", "Yuki"), ("ALBUM", "Night"), ("TITLE", "T"),
                                            ("TRACKNUMBER", "1/1")])
        zf.write(f, "Night/01.flac")
    assert client.post("/api/workspace/open", json={"path": "Acquisti/Yuki - Night.zip"}).status_code == 202
    wait_loaded(client)
    go(client, profile(client, manifest=True))
    doc = read_manifest(flac_root(settings) / "Yuki" / "Night" / "flacflow.json")
    assert doc["source"] == {"kind": "zip", "path": "Night", "zip": "Acquisti/Yuki - Night.zip"}


def test_manifest_not_written_when_an_album_file_fails(client, library, settings, monkeypatch):
    open_ws(client)
    prof = profile(client, manifest=True)
    pl = plan(client, ("flac",), None, profile=prof)
    real = runner.write_flac

    def flaky(src, dest, *a, **kw):  # noqa: ANN001, ANN002, ANN003
        if "E=mc2" in str(dest):
            raise OSError("disco pieno")
        return real(src, dest, *a, **kw)

    monkeypatch.setattr(runner, "write_flac", flaky)
    run = run_export(client, pl)
    assert run["totals"]["error"] >= 1
    # only the albums whose files all went through have a manifest
    names = {p.parent.name for p in flac_root(settings).rglob("flacflow.json")}
    assert "Blue" not in names and names
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    blue = next(i for i in items if i["kind"] == "manifest" and i["path"].startswith("Rina/Blue"))
    assert blue["status"] == "skipped" and "Non scritto" in blue["message"]
    with Session(client.app.state.engine) as s:
        rows = s.exec(select(HistoryFile).where(HistoryFile.kind == "manifest")).all()
        assert all("Blue" not in r.dest_path for r in rows)


def test_manifest_skip_policy_and_off_by_default(client, library, settings):
    open_ws(client)
    off = profile(client)
    pl = plan(client, ("flac",), None, profile=off)
    assert pl["manifests"] == []
    prof = profile(client, manifest=True)
    go(client, prof, names=["Blue"])
    pl = plan(client, ("flac",), None, profile=prof)
    assert any(m["exists"] for m in pl["manifests"])
    run = run_export(client, pl, conflict="skip")
    items = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    assert next(i for i in items if i["kind"] == "manifest" and "Blue" in i["path"])["status"] == "skipped"


def test_failed_extra_keeps_the_originals_safe(client, library, settings, monkeypatch):
    """A failed extra file makes the album "not exported": the cleanup will not touch it."""
    open_ws(client)
    prof = profile(client)
    pl = plan(client, ("flac",), None, profile=prof)
    real = runner.publish

    def evil(src, dst):  # noqa: ANN001
        real(src, dst)
        if str(dst).endswith(".pdf"):
            Path(dst).write_bytes(b"garbage")

    monkeypatch.setattr(runner, "publish", evil)
    run = run_export(client, pl)
    pv = client.get(f"/api/export/runs/{run['id']}/cleanup").json()
    blue = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    assert blue not in pv["album_ids"] and len(pv["album_ids"]) == 2
    assert "Blue" in str(pv["blocked"])


def test_liner_notes_are_verified_and_bound_to_preview(client, library, settings):
    open_ws(client)
    album = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    url = f"/api/albums/{album}/liner-notes"
    prof = profile(client, extra_exts=[], manifest=True)
    data = {"source": "Booklet", "text": "東京\r\nPiano"}
    assert client.put(url, json=data).status_code == 200
    assert client.put(url, json=data).status_code == 409
    old = plan(client, ("flac",), [album], profile=prof)
    notes = client.get(url).json()
    assert notes["text"] == "東京\nPiano\n"
    assert client.put(url, json={**notes, "text": "東京\nOrgan"}).status_code == 200
    pl, run = go(client, prof, names=["Blue"])
    assert old["token"] != pl["token"]
    assert run["totals"]["verified"] == run["totals"]["total"]
    out = flac_root(settings) / "Rina/Blue/liner-notes.txt"
    assert out.read_bytes() == "東京\nOrgan\n".encode()
    doc = json.loads((out.parent / "flacflow.json").read_bytes())
    entry = next(f for f in doc["files"] if f["path"] == out.name)
    assert entry["sha256"] == sha(out) and entry["liner_notes"]["source"] == "Booklet"
    assert entry["liner_notes"]["saved_at"] == client.get(url).json()["revision"]
    assert client.put(url, json={**client.get(url).json(), "text": ""}).status_code == 200
    assert not plan(client, ("flac",), [album], profile=prof)["extras"]


def test_liner_notes_collision(client, library, settings):
    path = settings.source / "Acquisti/Nested/Rina/Blue/liner-notes.txt"
    path.write_text("original")
    open_ws(client)
    album = next(a["id"] for a in client.get("/api/albums").json() if a["name"] == "Blue")
    url = f"/api/albums/{album}/liner-notes"
    assert client.put(url, json={"text": "other", "source": ""}).status_code == 200
    pl = plan(client, ("flac",), [album], profile=profile(client, extra_exts=["txt"]))
    assert not pl["ok"] and path.read_text() == "original"
    assert not plan(client, ("mp3",), [album])["extras"]


def test_bandcamp_preview_is_explicit_bounded_and_read_only(client, library, monkeypatch):
    from email.message import Message
    from io import BytesIO

    from flacflow.core.online import bandcamp

    open_ws(client)
    album = client.get("/api/albums").json()[0]["id"]
    url = f"/api/albums/{album}/liner-notes"
    calls = []

    def fetch(req, timeout):
        calls.append(req.full_url)
        result = BytesIO(b'<script type="application/ld+json">{"@type":"MusicAlbum","name":"Blue"}</script>'
                         b'<div data-tralbum="{&quot;current&quot;:{&quot;credits&quot;:&quot;Piano&quot;}}"></div>')
        result.headers = Message()
        result.headers["Content-Type"] = "text/html"
        return result

    monkeypatch.setattr(bandcamp.OPENER, "open", fetch)
    monkeypatch.setattr(bandcamp, "_next", 0)
    for bad in ["http://artist.bandcamp.com/album/a", "https://artist.bandcamp.com.evil.example/album/a",
                "https://artist.bandcamp.com/album/a?email=private", "https://artist.bandcamp.com@localhost/album/a"]:
        assert client.post(url + "/bandcamp", json={"url": bad}).status_code == 422
    good = "https://artist.bandcamp.com/album/a"
    assert client.post(url + "/bandcamp", json={"url": good}).json() == {
        "source": good, "text": "Piano", "title": "Blue",
    }
    assert client.post(url + "/bandcamp", json={"url": good}).status_code == 429
    assert not client.get(url).json()["text"]
    assert calls == [good]


def test_cleanup_warns_only_for_extras_without_an_identical_copy(client, library, settings):
    open_ws(client)
    _, run = go(client, profile(client, extra_files=True, cover_jpg=True), names=["Blue"])
    url = f"/api/export/runs/{run['id']}/cleanup"
    preview = client.get(url).json()
    assert preview["uncopied_count"] == 1
    assert {Path(f).name for f in preview["uncopied_extras"]} == {"._cover.jpg"}
    next(settings.export_flac.rglob("notes.pdf")).unlink()
    changed = client.get(url).json()
    assert changed["uncopied_count"] == 2
    assert changed["delete_token"] != preview["delete_token"]


def test_missing_manifest_is_not_created_for_skipped_tracks(client, library, settings):
    open_ws(client)
    go(client, profile(client), names=["Blue"])
    preview, run = go(client, profile(client, manifest=True), conflict="skip", names=["Blue"])
    manifest, = preview["manifests"]
    assert not manifest["exists"]
    rows = client.get(f"/api/export/runs/{run['id']}/items").json()["items"]
    assert next(row for row in rows if row["kind"] == "manifest")["status"] == "skipped"
    assert not (flac_root(settings) / manifest["path"]).exists()
