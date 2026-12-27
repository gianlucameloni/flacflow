"""Provider detection (DESIGN 14.10) and automatic mode (DESIGN 14.11)."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
import sqlalchemy as sa
from conftest import txt, wait_loaded, wait_until
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_integrity import wait_integrity

from flacflow.core import providers as pv
from flacflow.core.rules import AlbumContext, TrackState
from flacflow.core.rules.pipeline import RuleSpec
from flacflow.db.models import Album, Provider, Track, Workspace
from flacflow.db.session import alembic_config, make_engine, run_migrations
from flacflow.main import create_app
from flacflow.settings import Settings

# ------------------------------------------------------------------ helpers


def ts(i: int, tags: dict | None = None, filename: str | None = None) -> TrackState:
    name = filename or f"{i:02d}.flac"
    return TrackState(i, name, f"Album/{name}", "Album", None, None, tags or {}, [])


def ctx(*tracks: TrackState, folder: str = "Store/Album", zip_name: str | None = None) -> AlbumContext:
    return AlbumContext(1, folder, folder.rsplit("/", 1)[-1], None, list(tracks), zip_name=zip_name)


def prov(pid: int, name: str, **hints) -> Provider:
    return Provider(id=pid, name=name, hints=pv.normalize_hints(hints))


def book_of(*providers: Provider, rules: dict | None = None) -> pv.PipelineBook:
    return pv.PipelineBook({p.id: p for p in providers}, rules or {}, [])


# ------------------------------------------------------------------ hint scoring per type


def test_tag_hint_score_reason_and_fraction():
    p = prov(1, "Bandcamp", tags=[{"key": "COMMENT", "regex": r"bandcamp\.com"}])
    all_tracks = ctx(*[ts(i, {"comment": ["Visit https://x.Bandcamp.com"]}) for i in (1, 2)])
    ev = pv.provider_evidence(all_tracks, p, [])
    assert [e.kind for e in ev] == ["tag"]
    assert ev[0].contribution == pytest.approx(0.8)
    assert txt(ev[0].text) == "tag COMMENT: bandcamp.com"
    half = ctx(ts(1, {"COMMENT": ["bandcamp.com"]}), ts(2, {}))
    assert pv.provider_score(half, p, []) == pytest.approx(0.4)
    assert pv.provider_score(ctx(ts(1), ts(2)), p, []) == 0


def test_tag_hint_without_key_looks_at_every_tag():
    p = prov(1, "Q", tags=[{"key": "", "regex": "qobuz"}])
    c = ctx(ts(1, {"COPYRIGHT": ["bought on Qobuz"]}))
    ev = pv.provider_evidence(c, p, [])
    assert ev and txt(ev[0].text).startswith("un tag: qobuz")


def test_file_folder_and_zip_hints():
    p = prov(1, "O", file_regex=r"^\d+_\d+_", folder_regex="ototoy", zip_regex=r"^.+ - .+\.zip$")
    c = ctx(ts(1, filename="1_01_a.flac"), ts(2, filename="1_02_b.flac"), folder="2026 OTOTOY/Night", zip_name="Yuki - Night.zip")
    ev = {e.kind: e for e in pv.provider_evidence(c, p, [])}
    assert ev["file"].contribution == pytest.approx(0.5)
    assert ev["folder"].contribution == pytest.approx(0.4) and "OTOTOY" in txt(ev["folder"].text)
    assert ev["zip"].contribution == pytest.approx(0.4) and "ZIP" in txt(ev["zip"].text)
    assert pv.provider_score(c, p, []) == pytest.approx(1 - 0.5 * 0.6 * 0.6)
    # a ZIP hint needs a ZIP, a folder hint a matching path
    assert pv.provider_score(ctx(ts(1, filename="x.flac")), p, []) == 0


def test_provider_rules_count_as_file_evidence():
    spec = RuleSpec("tag_from_path", {"pattern": r"^(?P<track>\d+) - (?P<title>.+)$"})
    c = ctx(ts(1, filename="01 - a.flac"), ts(2, filename="zzz.flac"))
    ev = pv.provider_evidence(c, prov(1, "H"), [spec])
    assert ev[0].kind == "file" and ev[0].contribution == pytest.approx(0.25)


def test_legacy_hints_are_converted_and_bad_regex_rejected():
    h = pv.normalize_hints({"path_regex": "x", "tag_key": "COMMENT", "tag_regex": "bandcamp"})
    assert h == {"tags": [{"key": "COMMENT", "regex": "bandcamp"}], "file_regex": "", "folder_regex": "x", "zip_regex": ""}
    with pytest.raises(ValueError, match="regex non valida"):
        pv.normalize_hints({"zip_regex": "(("})
    with pytest.raises(ValueError):
        pv.normalize_hints({"tags": [{"key": "A", "regex": "(("}]})


# ------------------------------------------------------------------ threshold / margin


def test_auto_vs_suggestion_threshold_and_margin():
    a = prov(1, "A", tags=[{"key": "COMMENT", "regex": "aaa"}])
    b = prov(2, "B", file_regex="^01")
    c = ctx(ts(1, {"COMMENT": ["aaa"]}), ts(2, {"COMMENT": ["aaa"]}), ts(3, {"COMMENT": ["aaa"]}))
    d = pv.detect(c, book_of(a, b))
    assert d.provider_id == 1 and d.score == pytest.approx(0.8) and d.auto
    assert txt(d.reason) == "tag COMMENT: aaa"
    # file names alone never reach the default threshold: only a suggestion
    only_b = ctx(ts(1, filename="01 x.flac"), ts(2, filename="01 y.flac"))
    d2 = pv.detect(only_b, book_of(a, b))
    assert d2.provider_id == 2 and d2.score == pytest.approx(0.5) and not d2.auto
    # a lower threshold turns it into an assignment
    assert pv.detect(only_b, book_of(a, b), threshold=0.5).auto
    # too close to the runner-up: suggestion only
    both = ctx(ts(1, {"COMMENT": ["aaa"]}, "01 x.flac"), ts(2, {"COMMENT": ["aaa"]}, "01 y.flac"))
    b2 = prov(2, "B", tags=[{"key": "COMMENT", "regex": "aaa"}], file_regex="^01")
    d3 = pv.detect(both, book_of(prov(1, "A", tags=[{"key": "COMMENT", "regex": "aaa"}]), b2))
    assert d3.provider_id == 2 and not d3.auto  # 0.9 vs 0.8: inside the 0.2 margin
    assert pv.detect(both, book_of(prov(1, "A", tags=[{"key": "COMMENT", "regex": "aaa"}]), b2), margin=0.05).auto
    # a tie gives nothing
    tie = pv.detect(c, book_of(a, prov(2, "A2", tags=[{"key": "COMMENT", "regex": "aaa"}])))
    assert tie.provider_id is None and not tie.auto


def test_seed_hints_are_conservative_and_editable(client):
    by = {p["name"]: p for p in client.get("/api/providers").json()["providers"]}
    assert by["Bandcamp"]["hints"]["tags"] == [{"key": "COMMENT", "regex": r"bandcamp\.com"}]
    assert by["Bandcamp"]["hints"]["zip_regex"]
    assert by["OTOTOY"]["hints"]["file_regex"] == r"^\d+_\d+_"
    assert all(set(p["hints"]) == {"tags", "file_regex", "folder_regex", "zip_regex"} for p in by.values())
    assert all(p["auto"] == {"enabled": False, "allow_warnings": False, "export_profile_id": None, "cleanup": "keep"} for p in by.values())
    r = client.patch(f"/api/providers/{by['Qobuz']['id']}", json={"hints": {"tags": [{"key": "ISRC", "regex": "^FR"}], "zip_regex": "q"}})
    assert r.status_code == 200 and r.json()["hints"]["tags"] == [{"key": "ISRC", "regex": "^FR"}]


def bandcamp_album(make_flac, folder: Path, n: int = 2, comment="Visit https://x.bandcamp.com", **drop):
    for i in range(1, n + 1):
        tags = [
            ("ARTIST", "Glass"), ("ALBUMARTIST", "Glass"), ("ALBUM", "Tidal"), ("TITLE", f"Song {i}"),
            ("DATE", "2026"), ("DISCNUMBER", "1"), ("DISCTOTAL", "1"), ("TRACKNUMBER", str(i)),
            ("TRACKTOTAL", str(n)), ("COMMENT", comment),
        ]
        tags = [t for t in tags if t[0] not in drop]
        make_flac(folder / f"Glass - Tidal - {i:02d} Song {i}.flac", tags)
    return folder


def test_detection_at_load_assigns_and_explains(client, settings, make_flac):
    bandcamp_album(make_flac, settings.source / "Acquisti" / "Glass - Tidal")
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    wait_loaded(client)
    # the hook runs after the load: wait until it has assigned the provider
    a = wait_until(lambda: next((x for x in client.get("/api/albums").json() if x["provider_id"] is not None), None), 20, 0.05, "the provider assignment")
    assert a["provider_name"] == "Bandcamp"
    assert a["provider_reason"].startswith("tag COMMENT: bandcamp.com")
    assert a["suggestion_reason"].startswith("tag COMMENT: bandcamp.com")


def test_uncertain_album_stays_a_suggestion(client, settings, make_flac):
    bandcamp_album(make_flac, settings.source / "Acquisti" / "Glass - Tidal", comment="nothing here")
    client.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(client)
    (a,) = client.get("/api/albums").json()
    assert a["provider_id"] is None and a["provider_reason"] is None
    assert a["suggested_provider_name"] == "Bandcamp" and a["suggestion_score"] == pytest.approx(0.5)
    assert a["suggestion_reason"]


def test_thresholds_are_settings(client, settings, make_flac):
    g = client.get("/api/settings/general").json()
    assert g["detect_threshold"] == 0.7 and g["detect_margin"] == 0.2
    r = client.put("/api/settings/general", json={"detect_threshold": 0.4, "detect_margin": 0.1})
    assert r.json()["detect_threshold"] == 0.4 and r.json()["detect_margin"] == 0.1
    assert client.put("/api/settings/general", json={"detect_threshold": 0}).status_code == 400
    assert client.put("/api/settings/general", json={"detect_margin": 1.5}).status_code == 400
    bandcamp_album(make_flac, settings.source / "Acquisti" / "A", comment="nothing here")
    client.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(client)
    # 0.5 now reaches the lowered threshold
    a = wait_until(lambda: next((x for x in client.get("/api/albums").json() if x["provider_id"]), None), 20, 0.05, "the provider assignment")
    assert a["provider_name"] == "Bandcamp"


def test_hints_test_endpoint_uses_unsaved_hints(client, settings, make_flac):
    bandcamp_album(make_flac, settings.source / "Acquisti" / "A", comment="nothing here")
    client.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(client)
    pid = {p["name"]: p["id"] for p in client.get("/api/providers").json()["providers"]}["Qobuz"]
    r = client.post(f"/api/providers/{pid}/test-hints", json={"hints": None}).json()
    assert r["albums"][0]["verdict"] in ("none", "other") and r["threshold"] == 0.7
    trial = {"tags": [{"key": "ALBUM", "regex": "tidal"}]}
    r = client.post(f"/api/providers/{pid}/test-hints", json={"hints": trial}).json()
    row = r["albums"][0]
    assert row["score"] == pytest.approx(0.8) and row["verdict"] == "auto" and row["reason"] == "tag ALBUM: tidal"
    assert client.post(f"/api/providers/{pid}/test-hints", json={"hints": {"zip_regex": "(("}}).status_code == 422


def test_settings_file_round_trip_with_hints_auto_and_thresholds(client):
    by = {p["name"]: p for p in client.get("/api/providers").json()["providers"]}
    prof = client.get("/api/export-profiles").json()[0]
    client.put("/api/settings/general", json={"detect_threshold": 0.9})
    r = client.patch(f"/api/providers/{by['OTOTOY']['id']}", json={"auto": {
        "enabled": True, "allow_warnings": True, "export_profile_id": prof["id"], "cleanup": "archive"}})
    assert r.status_code == 200
    doc = client.get("/api/settings/file").json()
    o = next(p for p in doc["providers"] if p["name"] == "OTOTOY")
    assert o["auto"] == {"enabled": True, "allow_warnings": True, "export_profile": prof["name"], "cleanup": "archive"}
    assert doc["general"]["detect_threshold"] == 0.9
    client.patch(f"/api/providers/{by['OTOTOY']['id']}", json={"auto": {"enabled": False}})
    client.put("/api/settings/general", json={"detect_threshold": 0.7})
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).status_code == 200
    again = {p["name"]: p for p in client.get("/api/providers").json()["providers"]}["OTOTOY"]
    assert again["auto"]["enabled"] and again["auto"]["cleanup"] == "archive" and again["auto"]["export_profile_id"] == (
        {p["name"]: p["id"] for p in client.get("/api/export-profiles").json()}[prof["name"]])
    assert client.get("/api/settings/general").json()["detect_threshold"] == 0.9
    bad = {**doc, "providers": [{**o, "auto": {**o["auto"], "cleanup": "delete"}}]}
    assert client.post("/api/settings/file/preview", json={"document": bad}).json()["valid"] is False


# ------------------------------------------------------------------ migration 0020


def test_migration_0020_converts_hints_and_seeds_builtin(tmp_path):
    from alembic import command

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0019")
        for pos, (name, hints) in enumerate([
            ("OTOTOY", '{"path_regex": "", "tag_key": "", "tag_regex": ""}'),
            ("Bandcamp", '{"path_regex": "", "tag_key": "COMMENT", "tag_regex": "bandcamp"}'),
            ("Mine", '{"path_regex": "shop", "tag_key": "LABEL", "tag_regex": "^X"}'),
            ("Qobuz", "{}"),
        ]):
            conn.execute(sa.text("INSERT INTO provider (name, use_common, hints, position) VALUES (:n, 1, :h, :p)"),
                         {"n": name, "h": hints, "p": pos})
        conn.execute(sa.text("INSERT INTO workspace (root_rel, name, status, warnings, created_at, track_count, album_count, undo_cursor, source_kind)"
                             " VALUES ('x', 'x', 'loaded', '[]', '2020-01-01', 0, 0, 0, 'folder')"))
    run_migrations(engine)
    with Session(engine) as s:
        rows = {p.name: p for p in s.exec(select(Provider)).all()}
        assert rows["OTOTOY"].hints["file_regex"] == r"^\d+_\d+_"
        assert rows["Bandcamp"].hints["tags"] == [{"key": "COMMENT", "regex": r"bandcamp\.com"}]
        assert rows["Mine"].hints == {"tags": [{"key": "LABEL", "regex": "^X"}], "file_regex": "", "folder_regex": "shop", "zip_regex": ""}
        assert rows["Qobuz"].hints["tags"][0]["regex"] == "qobuz"
        assert all(p.auto == {} for p in rows.values())  # {} = off (normalised on read)
        assert s.exec(select(Workspace)).one().automatic is False
    with engine.connect() as conn:
        cols = {r[1] for r in conn.execute(sa.text("PRAGMA table_info(historyrun)"))}
        assert {"automatic", "auto_outcome"} <= cols
        assert {r[1] for r in conn.execute(sa.text("PRAGMA table_info(album)"))} >= {"provider_reason"}
        assert "AUTOINCREMENT" in conn.execute(sa.text("select sql from sqlite_master where name='workspace'")).scalar().upper()
    engine.dispose()


# ------------------------------------------------------------------ automatic mode


@pytest.fixture
def aset(tmp_path: Path, settings: Settings) -> Settings:
    return Settings(
        source=settings.source, export_flac=settings.export_flac, export_mp3=settings.export_mp3,
        config=settings.config, archive_roots=str(tmp_path / "archive"),
    )


@pytest.fixture
def aclient(aset: Settings):
    with TestClient(create_app(aset)) as c:
        auto = c.app.state.automatic
        auto.poll = 0.05
        auto.sent = []  # type: ignore[attr-defined]
        auto.notify = lambda ev, d: auto.sent.append((ev, d))  # type: ignore[attr-defined]
        c.app.state.purchases.scan()  # consumes the "first pass" (everything is new after a restart)
        yield c


def flac_only_profile(client: TestClient) -> dict:
    p = client.get("/api/export-profiles").json()[0]
    body = {"name": p["name"], "flac": {**p["flac"], "extra_files": False}, "mp3": {**p["mp3"], "enabled": False},
            "opus": {**p["opus"], "enabled": False}}
    r = client.put(f"/api/export-profiles/{p['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def enable(client: TestClient, name="Bandcamp", **auto) -> dict:
    prof = flac_only_profile(client)
    pid = {p["name"]: p["id"] for p in client.get("/api/providers").json()["providers"]}[name]
    body = {"enabled": True, "allow_warnings": False, "export_profile_id": prof["id"], "cleanup": "keep", **auto}
    r = client.patch(f"/api/providers/{pid}", json={"auto": body})
    assert r.status_code == 200, r.text
    return prof


def wait_outcome(client: TestClient, path: str, status: set[str] | None = None, timeout: float = 60) -> dict:
    auto = client.app.state.automatic
    status = status or {"done", "needs_attention"}

    def done():
        o = auto.outcome(path)
        return o if o and o["status"] in status and not auto.is_active() else None

    return wait_until(done, timeout, what=f"the outcome of {path}")


def submit(client: TestClient, path: str) -> int:
    return client.app.state.automatic.submit([path])


def db_count(client: TestClient, model) -> int:  # noqa: ANN001
    with Session(client.app.state.engine) as s:
        return len(s.exec(select(model)).all())


def flacs(root: Path) -> list[Path]:
    return sorted(root.rglob("*.flac"))


def test_never_delete_and_profile_validation(aclient):
    pid = {p["name"]: p["id"] for p in aclient.get("/api/providers").json()["providers"]}["Bandcamp"]
    assert aclient.patch(f"/api/providers/{pid}", json={"auto": {"enabled": True, "cleanup": "delete"}}).status_code == 422
    assert aclient.patch(f"/api/providers/{pid}", json={"auto": {"enabled": True, "export_profile_id": 999}}).status_code == 422
    assert aclient.patch(f"/api/providers/{pid}", json={"auto": {"cleanup": "keep"}}).json()["auto"]["enabled"] is False
    # even a stored "delete" can never run: it reads back as off
    with Session(aclient.app.state.engine) as s:
        p = s.get(Provider, pid)
        p.auto = {"enabled": True, "cleanup": "delete"}
        s.add(p)
        s.commit()
        assert pv.auto_of(p)["enabled"] is False and pv.auto_of(p)["cleanup"] == "keep"


def test_happy_path_keep(aclient, aset, make_flac):
    prof = enable(aclient)
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    before = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in flacs(src)]
    assert submit(aclient, "Acquisti/Glass - Tidal") == 1
    o = wait_outcome(aclient, "Acquisti/Glass - Tidal")
    assert o["status"] == "done", o
    out = flacs(aset.export_flac)
    assert len(out) == 2
    assert [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in flacs(src)] == before  # Lascia
    ev = aclient.app.state.automatic.sent
    assert [e for e, _ in ev] == ["auto_done"]
    assert ev[0][1]["provider"] == "Bandcamp" and ev[0][1]["profile"] == prof["name"] and ev[0][1]["mode"] == "keep"
    # the workspace was discarded, nothing of it is left
    assert aclient.get("/api/workspace").json()["status"] == "empty"
    assert db_count(aclient, Workspace) == 0 and db_count(aclient, Track) == 0 and db_count(aclient, Album) == 0
    # history: informational entry flagged as automatic
    runs = aclient.get("/api/export-history").json()["runs"]
    assert runs[0]["automatic"] is True and "Bandcamp" in runs[0]["auto_outcome"]
    watcher = aclient.app.state.purchases
    watcher.settle_seconds = 0
    assert watcher.scan(force=True).found == []
    held = aclient.get("/api/purchases").json()["held"]
    assert any(i["path"] == "Acquisti/Glass - Tidal" and i["state"] == "processed" for i in held)
    # (the user's own notifications of export/cleanup were not sent for the internal run)


def test_happy_path_archive(aclient, aset, make_flac):
    enable(aclient, cleanup="archive")
    arch = aset.archive_root_paths[0]
    assert aclient.put("/api/settings/general", json={"archive_dir": str(arch / "Originali")}).status_code == 200
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    submit(aclient, "Acquisti/Glass - Tidal")
    o = wait_outcome(aclient, "Acquisti/Glass - Tidal")
    assert o["status"] == "done", o
    assert not src.exists()  # moved to the archive; the emptied purchase folder is removed too
    assert (aset.source / "Acquisti").is_dir()
    assert len(flacs(arch)) == 2 and len(flacs(aset.export_flac)) == 2
    assert [e for e, _ in aclient.app.state.automatic.sent] == ["auto_done"]
    assert aclient.app.state.automatic.sent[0][1]["mode"] == "archive"


def attention(client: TestClient, path: str) -> str:
    o = wait_outcome(client, path)
    assert o["status"] == "needs_attention", o
    ev = client.app.state.automatic.sent
    assert [e for e, _ in ev][-1] == "auto_attention" and ev[-1][1]["reason"] == o["reason"]
    assert client.get("/api/workspace").json()["status"] == "empty"
    assert db_count(client, Workspace) == 0 and db_count(client, Track) == 0
    return o["reason"]


def test_stops_on_warning_unless_allowed(aclient, aset, make_flac):
    enable(aclient)
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal", DATE=1)  # DATE missing
    before = [(p.name, p.stat().st_mtime_ns) for p in flacs(src)]
    submit(aclient, "Acquisti/Glass - Tidal")
    reason = attention(aclient, "Acquisti/Glass - Tidal")
    reason = txt(reason)
    assert "DATE" in reason or "Avviso" in reason or "mancan" in reason.lower()
    assert flacs(aset.export_flac) == [] and [(p.name, p.stat().st_mtime_ns) for p in flacs(src)] == before
    # the purchase stays in the bell with the reason (memory only)
    aclient.app.state.purchases.settle_seconds = 0
    aclient.app.state.purchases.on_new = None  # (the purchase was submitted by hand above)
    aclient.app.state.purchases.scan(force=True)
    item = next(i for i in aclient.get("/api/purchases").json()["items"] if i["path"] == "Acquisti/Glass - Tidal")
    assert item["auto"]["status"] == "needs_attention" and item["auto"]["reason"] == reason
    assert aclient.get("/api/export-history").json()["runs"][0]["auto_outcome"].startswith("Richiede intervento")
    # with warnings allowed the same purchase goes through
    enable(aclient, allow_warnings=True)
    submit(aclient, "Acquisti/Glass - Tidal")
    o = wait_outcome(aclient, "Acquisti/Glass - Tidal")
    assert o["status"] == "done", o
    assert len(flacs(aset.export_flac)) == 2


def test_stops_on_validation_error_in_the_export_plan(aclient, aset, make_flac):
    # Qobuz has no rule that fills TITLE from the file name, so the export plan cannot name the files
    enable(aclient, "Qobuz", allow_warnings=True)
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal", comment="bought on Qobuz", TITLE=1)
    submit(aclient, "Acquisti/Glass - Tidal")
    reason = attention(aclient, "Acquisti/Glass - Tidal")
    reason = txt(reason)
    assert "errori" in reason.lower() or "errore" in reason.lower()
    assert flacs(aset.export_flac) == [] and len(flacs(src)) == 2


def test_stops_on_occupied_destination_and_never_overwrites(aclient, aset, make_flac):
    enable(aclient)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    submit(aclient, "Acquisti/Glass - Tidal")
    assert wait_outcome(aclient, "Acquisti/Glass - Tidal")["status"] == "done"
    first = flacs(aset.export_flac)
    stamp = [(p, p.stat().st_mtime_ns, p.stat().st_size) for p in first]
    submit(aclient, "Acquisti/Glass - Tidal")  # Lascia: the source is still there, so is the export
    reason = attention(aclient, "Acquisti/Glass - Tidal")
    assert "occupato" in txt(reason) and "non sovrascrivo" in txt(reason)
    assert [(p, p.stat().st_mtime_ns, p.stat().st_size) for p in flacs(aset.export_flac)] == stamp


def test_stops_on_other_audio_in_album_folder_even_when_warnings_are_allowed(aclient, aset, make_flac):
    enable(aclient, allow_warnings=True)
    rel = "Acquisti/Glass - Tidal"
    bandcamp_album(make_flac, aset.source / rel)
    submit(aclient, rel)
    assert wait_outcome(aclient, rel)["status"] == "done"
    for i, path in enumerate(flacs(aset.export_flac)):
        path.rename(path.with_name(f"Earlier edition {i}.flac"))
    previous = flacs(aset.export_flac)
    submit(aclient, rel)
    reason = attention(aclient, rel)
    assert reason["code"] == "auto.review_album_folder"
    assert reason["params"]["warning"]["code"] == "plan.unplanned_folder_audio"
    assert flacs(aset.export_flac) == previous


def test_stops_on_integrity_failure(aclient, aset, make_flac):
    enable(aclient)
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    bad = flacs(src)[0]
    data = bytearray(bad.read_bytes())
    data[-30] ^= 0xFF
    data[-31] ^= 0xFF
    bad.write_bytes(bytes(data))
    submit(aclient, "Acquisti/Glass - Tidal")
    reason = attention(aclient, "Acquisti/Glass - Tidal")
    assert "integrità" in txt(reason)
    assert flacs(aset.export_flac) == []


def test_not_recognised_or_provider_off_is_left_alone(aclient, aset, make_flac):
    # nothing has the mode on: nothing is even queued
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    assert submit(aclient, "Acquisti/Glass - Tidal") == 0
    # mode on for Bandcamp, but this purchase is not recognised with certainty: silently left to the user
    enable(aclient)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Other", comment="nothing")
    assert submit(aclient, "Acquisti/Other") == 1  # queued; the loop then looks at it and leaves it alone
    auto = aclient.app.state.automatic
    wait_until(lambda: not auto.is_active() and not auto.view()["queued"], 20, 0.05, "the queue to drain")
    assert aclient.app.state.automatic.outcome("Acquisti/Other") is None
    assert aclient.app.state.automatic.sent == [] and flacs(aset.export_flac) == []
    assert db_count(aclient, Workspace) == 0


@pytest.mark.parametrize("state", ["ignored", "deferred"])
def test_automatic_claim_drops_purchase_held_after_discovery(aclient, aset, make_flac, state):
    enable(aclient)
    auto = aclient.app.state.automatic
    auto.stop()
    auto._stop.clear()  # drive claims explicitly, without the polling thread
    watcher = aclient.app.state.purchases
    watcher.settle_seconds = 0
    for name in ("First", "Second"):
        make_flac(aset.source / name / "01.flac", [("TITLE", name)])
    watcher.scan(force=True)
    assert auto.outcome("First")["status"] == "queued"
    url = "/api/purchases/ignore" if state == "ignored" else "/api/purchases/state"
    assert aclient.post(url, json={"paths": ["First"], "state": state}).status_code == 200
    assert auto._take() is None
    assert auto.outcome("First") is None
    assert auto._take() == "Second"
    assert aclient.post(url, json={"paths": ["Second"], "state": state}).status_code == 200
    assert auto.view()["active"]["path"] == "Second"


def test_automatic_job_waits_for_the_user_workspace_and_is_isolated(aclient, aset, make_flac, monkeypatch):
    enable(aclient)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    make_flac(aset.source / "Mine" / "x" / "01.flac", [("TITLE", "t"), ("ARTIST", "a")])
    # the user's workspace is open: the job queues and the user's workspace is untouched
    assert aclient.post("/api/workspace/open", json={"path": "Mine"}).status_code == 202
    wait_loaded(aclient)
    ws = aclient.get("/api/workspace").json()
    auto = aclient.app.state.automatic
    looked = threading.Event()  # set when the loop looked at the queue and found the app busy
    orig_take = auto._take

    def take():  # noqa: ANN202
        got = orig_take()
        if got is None and auto.view()["queued"]:
            looked.set()
        return got

    monkeypatch.setattr(auto, "_take", take)
    submit(aclient, "Acquisti/Glass - Tidal")
    assert looked.wait(10)  # the loop did consider the job and held it back
    assert aclient.app.state.automatic.outcome("Acquisti/Glass - Tidal")["status"] == "queued"
    assert aclient.app.state.automatic.view() == {"active": None, "queued": 1}
    assert aclient.get("/api/workspace").json()["id"] == ws["id"]
    assert flacs(aset.export_flac) == []
    # closing the user's workspace lets the job start
    assert aclient.delete("/api/workspace?discard=true").status_code == 204
    assert wait_outcome(aclient, "Acquisti/Glass - Tidal")["status"] == "done"
    assert len(flacs(aset.export_flac)) == 2


def test_internal_workspace_is_invisible_and_excludes_other_jobs(aclient, aset, make_flac, monkeypatch):
    enable(aclient)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    auto = aclient.app.state.automatic
    in_export, release = threading.Event(), threading.Event()
    orig = auto._stage_to

    def hold(stage: str) -> None:
        orig(stage)
        if stage == "export":
            in_export.set()
            release.wait(30)

    monkeypatch.setattr(auto, "_stage_to", hold)
    submit(aclient, "Acquisti/Glass - Tidal")
    assert in_export.wait(30)
    try:
        assert auto.view()["active"]["stage"] == "export"
        assert aclient.get("/api/automatic").json()["active"]["name"] == "Glass - Tidal"
        assert aclient.get("/api/workspace").json() == {"status": "empty"}  # the user sees no workspace
        assert aclient.get("/api/albums").status_code == 404
        r = aclient.post("/api/workspace/open", json={"path": "Acquisti"})
        assert r.status_code == 409 and "automatica" in r.json()["detail"]
        assert aclient.delete("/api/workspace?discard=true").status_code == 409
        # folder check / Applica struttura are refused while the job runs (mutual exclusion)
        assert aclient.post("/api/folder-check", json={"path": str(aset.export_flac)}).status_code == 409
        assert aclient.post("/api/restructure/preview", json={"path": str(aset.export_flac), "template": "{artist}/{title}"}).status_code == 409
        # the bell shows the job as running
        aclient.app.state.purchases.settle_seconds = 0
        aclient.app.state.purchases.on_new = None
        aclient.app.state.purchases.scan(force=True)
        item = next(i for i in aclient.get("/api/purchases").json()["items"] if i["path"] == "Acquisti/Glass - Tidal")
        assert item["auto"]["status"] == "running" and item["auto"]["provider"] == "Bandcamp"
    finally:
        release.set()
    assert wait_outcome(aclient, "Acquisti/Glass - Tidal")["status"] == "done"


def test_a_leftover_internal_workspace_is_discarded_at_startup(aset, make_flac):
    make_flac(aset.source / "Acquisti" / "A" / "01.flac", [("TITLE", "t")])
    engine = make_engine(aset.db_path)
    run_migrations(engine)
    with Session(engine) as s:
        s.add(Workspace(root_rel="Acquisti/A", name="A", status="loaded", automatic=True))
        s.commit()
    engine.dispose()
    with TestClient(create_app(aset)) as c:
        assert c.get("/api/workspace").json() == {"status": "empty"}
        assert c.post("/api/workspace/open", json={"path": "Acquisti/A"}).status_code == 202  # slot is free


def test_only_new_purchases_trigger_a_job_not_the_first_pass(aset, make_flac, monkeypatch):
    from flacflow.core.purchases import PurchaseWatcher

    # Drive each scan explicitly. With settling disabled the startup thread could
    # otherwise discover a half-written album as well as the completed purchase.
    monkeypatch.setattr(PurchaseWatcher, "start", lambda self: None)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    with TestClient(create_app(aset)) as c:
        calls: list[list[str]] = []
        w = c.app.state.purchases
        w.settle_seconds = 0
        w.on_new = calls.append
        w.scan(force=True)
        assert calls == []  # the summary notification only; nothing is processed
        bandcamp_album(make_flac, aset.source / "Acquisti" / "Another")
        w.scan(force=True)
        w.scan(force=True)  # an unchanged purchase must not be announced twice
        assert calls == [["Acquisti/Another"]]


def test_job_slot_is_atomic_between_the_automatic_claim_and_other_starters(aclient, aset, make_flac):
    """Two starters race for the single slot: exactly one wins, whichever order the threads take."""
    enable(aclient)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    make_flac(aset.source / "Mine" / "x" / "01.flac", [("TITLE", "t"), ("ARTIST", "a")])
    auto = aclient.app.state.automatic
    for _ in range(5):
        barrier = threading.Barrier(2)
        results: dict[str, int] = {}

        def opener(barrier=barrier, results=results) -> None:  # noqa: ANN001
            barrier.wait()
            results["open"] = aclient.post("/api/workspace/open", json={"path": "Mine"}).status_code

        def claimer(barrier=barrier) -> None:  # noqa: ANN001
            barrier.wait()
            submit(aclient, "Acquisti/Glass - Tidal")

        ts_ = [threading.Thread(target=opener), threading.Thread(target=claimer)]
        for t in ts_:
            t.start()
        for t in ts_:
            t.join(30)
        end = time.time() + 40
        while time.time() < end:
            # the invariant: never the user's workspace and an active automatic job together
            with Session(aclient.app.state.engine) as s:
                rows = s.exec(select(Workspace)).all()
            assert len(rows) <= 1
            if not rows and not auto.is_active() and not auto.view()["queued"]:
                break
            if rows and not rows[0].automatic and rows[0].status == "loaded":
                assert not auto.is_active()
                aclient.delete("/api/workspace?discard=true")
            time.sleep(0.05)
        assert results["open"] in (202, 409)
        wait_outcome(aclient, "Acquisti/Glass - Tidal")
        for p in list(aset.export_flac.rglob("*")):
            if p.is_file():
                p.unlink()
        auto._outcomes.clear()


def test_simulation_uses_projected_tags_and_occupied_paths_without_writing(aclient, aset, make_flac):
    profile = enable(aclient, allow_warnings=True)
    src = bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal", TITLE=True)
    assert aclient.post("/api/workspace/open", json={"path": "Acquisti/Glass - Tidal"}).status_code == 202
    wait_loaded(aclient)
    # Opening the workspace starts integrity checks. Let them finish before snapshotting tracks.
    assert wait_integrity(aclient)["summary"]["ok"] == 2
    history = aclient.get("/api/history").json()
    album = aclient.get("/api/albums").json()[0]
    tracks = aclient.get(f"/api/albums/{album['id']}/tracks").json()["tracks"]
    files = {path: path.read_bytes() for path in flacs(src)}

    response = aclient.get("/api/automatic/simulate")
    assert response.status_code == 200, response.text
    simulation = response.json()
    assert simulation["status"] == "ready", simulation
    assert simulation["profile"] == profile["name"] and simulation["allow_warnings"] is True
    row, = simulation["albums"]
    assert row["provider"] == "Bandcamp"
    assert row["rule_changes"] == 2 and row["items"] == 2
    assert "Song 1" in row["outputs"][0]["path"]
    assert not flacs(aset.export_flac)
    assert not aclient.get("/api/export-history").json()["runs"]

    target = aset.export_flac / row["outputs"][0]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"existing destination")
    simulation = aclient.get("/api/automatic/simulate").json()
    assert simulation["status"] == "blocked"
    assert simulation["albums"][0]["outputs"][0]["exists"] is True
    assert target.read_bytes() == b"existing destination"
    assert aclient.get("/api/history").json() == history
    assert aclient.get(f"/api/albums/{album['id']}/tracks").json()["tracks"] == tracks
    assert {path: path.read_bytes() for path in flacs(src)} == files


def test_simulation_keeps_mixed_purchases_together(aclient, aset, make_flac):
    enable(aclient)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Something else", comment="No provider")
    aclient.post("/api/workspace/open", json={"path": "Acquisti"})
    wait_loaded(aclient)
    result = aclient.get("/api/automatic/simulate").json()
    assert result["status"] == "blocked"
    assert len(result["albums"]) == 2 and not any(a["outputs"] for a in result["albums"])
    assert not flacs(aset.export_flac)


def test_automatic_purchase_with_copies_is_prepared_for_review(aclient, aset, make_flac):
    enable(aclient, cleanup="archive", allow_warnings=True)
    rel = "Acquisti/Bundle"
    root = aset.source / rel
    for folder in ("First", "Second"):
        bandcamp_album(make_flac, root / folder)
    files = {path: path.read_bytes() for path in flacs(root)}
    assert submit(aclient, rel) == 1
    assert wait_outcome(aclient, rel, {"prepared", "needs_attention"})["status"] == "prepared"
    workspace = aclient.get("/api/workspace").json(raw=True)
    assert workspace["assisted"]["reason"]["code"] == "versions.pending"
    assert len(aclient.get("/api/workspace/versions").json()["groups"]) == 1
    assert aclient.get("/api/history").json()["items"] == []
    assert aclient.get("/api/export/runs").json() == []
    assert {path: path.read_bytes() for path in flacs(root)} == files


def test_assisted_purchase_hands_off_verified_workspace_for_explicit_approval(aclient, aset, make_flac):
    profile = enable(aclient, assisted=True, cleanup="archive", allow_warnings=True)
    rel = "Acquisti/Glass - Tidal"
    root = bandcamp_album(make_flac, aset.source / rel, TITLE=True)
    files = {path: path.read_bytes() for path in flacs(root)}
    assert submit(aclient, rel) == 1
    assert wait_outcome(aclient, rel, {"prepared", "needs_attention"})["status"] == "prepared"
    ws = aclient.get("/api/workspace").json()
    assert ws["status"] == "loaded" and ws["root_rel"] == rel
    assert ws["assisted"] == {
        "provider": "Bandcamp", "profile_id": profile["id"], "status": "ready", "reason": None,
    }
    assert db_count(aclient, Workspace) == 1
    assert aclient.get("/api/integrity").json()["summary"]["ok"] == 2
    assert aclient.get("/api/history").json() == {"cursor": 0, "items": []}
    assert aclient.get("/api/export/runs").json() == []
    assert aclient.get("/api/export-history").json()["runs"] == []
    assert not flacs(aset.export_flac)
    assert {path: path.read_bytes() for path in flacs(root)} == files

    [album] = aclient.get("/api/albums").json()
    scope = {"album_ids": [album["id"]]}
    draft = aclient.post("/api/pipeline/preview", json=scope).json()
    assert draft["changed_tracks"] == 2
    assert aclient.post("/api/pipeline/apply", json={**scope, "token": draft["token"]}).status_code == 200
    assert not flacs(aset.export_flac)
    request = {"profile_id": profile["id"], "destinations": ["flac"], **scope}
    preview = aclient.post("/api/export/plan", json=request).json()
    assert preview["ok"]
    run = aclient.post("/api/export/runs", json={**request, "token": preview["token"]})
    assert run.status_code == 202, run.text
    wait_until(lambda: not aclient.app.state.exporter.is_running(), 20, 0.05, "approved export")
    assert len(flacs(aset.export_flac)) == 2
    assert {path: path.read_bytes() for path in flacs(root)} == files
    assert aclient.delete("/api/workspace?discard=true").status_code == 204
    assert aclient.get("/api/workspace").json()["status"] == "empty"


def test_assisted_settings_round_trip_with_default_export_profile(client):
    pid = next(p["id"] for p in client.get("/api/providers").json()["providers"] if p["name"] == "Bandcamp")
    body = {"enabled": True, "assisted": True, "export_profile_id": None}
    assert client.patch(f"/api/providers/{pid}", json={"auto": body}).status_code == 200
    doc = client.get("/api/settings/file").json()
    row = next(p for p in doc["providers"] if p["name"] == "Bandcamp")
    assert row["auto"]["assisted"] and row["auto"]["export_profile"] is None
    assert client.patch(f"/api/providers/{pid}", json={"auto": {"enabled": False}}).status_code == 200
    assert client.post("/api/settings/file/import", json={"document": doc, "mode": "replace"}).status_code == 200
    saved = next(p for p in client.get("/api/providers").json()["providers"] if p["name"] == "Bandcamp")
    assert {key: saved["auto"][key] for key in body} == body
    assert client.patch(f"/api/providers/{pid}", json={"auto": {"assisted": "false"}}).status_code == 422


def test_stopping_automatic_mode_leaves_workspace_until_encoder_exits(aclient, aset, make_flac, monkeypatch):
    from flacflow.db.models import ExportRun

    enable(aclient)
    bandcamp_album(make_flac, aset.source / "Acquisti" / "Glass - Tidal")
    exporter = aclient.app.state.exporter
    running = threading.Event()
    release = threading.Event()
    run = exporter._run

    def hold(*args):
        running.set()
        release.wait(25)
        run(*args)

    monkeypatch.setattr(exporter, "_run", hold)
    try:
        assert submit(aclient, "Acquisti/Glass - Tidal") == 1
        assert running.wait(15)
        aclient.app.state.automatic.stop()
        assert exporter.is_running()
        assert db_count(aclient, Workspace) == db_count(aclient, ExportRun) == 1
        assert db_count(aclient, Track) > 0
    finally:
        release.set()
        exporter.shutdown()


def test_interrupted_automatic_export_reopens_for_manual_recovery(aset):
    from flacflow.db.models import ExportRun

    engine = make_engine(aset.db_path)
    run_migrations(engine)
    with Session(engine) as session:
        ws = Workspace(root_rel="Acquisti/A", name="A", status="loaded", automatic=True)
        session.add(ws)
        session.flush()
        session.add(ExportRun(workspace_id=ws.id, status="running", profile_name="Standard"))
        session.commit()
    engine.dispose()
    with TestClient(create_app(aset)) as client:
        assert client.get("/api/workspace").json()["status"] == "loaded"
        with Session(client.app.state.engine) as session:
            assert session.exec(select(ExportRun)).one().status == "interrupted"
            assert not session.exec(select(Workspace)).one().automatic


@pytest.mark.parametrize(("album", "held", "state"), [
    ("Store/Album", "Store/Album", "ignored"),
    ("Store/Artist/Album", "Store/Artist/Album", "deferred"),
    ("Store/Album", "Store", "ignored"),
])
def test_catalog_hold_before_first_detection_blocks_auto_archive(aclient, aset, make_flac, album, held, state):
    enable(aclient, cleanup="archive")
    watcher = aclient.app.state.purchases
    watcher.stop()
    watcher.settle_seconds = 0
    auto = aclient.app.state.automatic
    auto.stop()
    auto._stop.clear()
    src = bandcamp_album(make_flac, aset.source / album)
    assert aclient.post("/api/purchases/state", json={"paths": [held], "state": state}).is_success
    catalog = aclient.get("/api/source/catalog?refresh=true").json()
    assert catalog["albums"][0]["state"] == state
    assert auto._take() is None
    assert auto.view()["queued"] == 0
    assert len(flacs(src)) == 2 and not flacs(aset.export_flac)
    assert aclient.post("/api/purchases/state", json={"paths": ["Store"], "state": "inbox"}).is_success
    assert aclient.get("/api/source/catalog").json()["albums"][0]["state"] == "inbox"
    purchase = "/".join(album.split("/")[:2])
    assert auto.submit([purchase]) == 1
    assert auto._take() == purchase
