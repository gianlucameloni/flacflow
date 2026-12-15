"""Lyrics from LRCLIB (DESIGN 18.1): client, job, whitelist migration, .lrc export, restructure."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import wait_until
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from sqlmodel import Session, select
from test_cleanup import album_id, open_ws
from test_export import plan, run_export
from test_export_opus_aac_playlists import put_profile
from test_restructure import make_album, rels, root, run, wait_job  # noqa: F401  (fixtures)

from flacflow.core import lyrics as ly
from flacflow.core.export import lossy_encoder
from flacflow.core.export.lrc import lrc_text
from flacflow.core.lyrics import fetch_lyrics, plain_from_synced
from flacflow.core.providers import LYRICS_TAGS
from flacflow.db.models import HistoryFile, Rule, Track
from flacflow.main import create_app
from flacflow.settings import Settings

SYNCED = "[ar: Someone]\n[00:01.00]Hello there\n[00:05.50]General\n"
needs_opus = pytest.mark.skipif(lossy_encoder.encoder_missing("opus") is not None, reason="no libopus")
needs_aac = pytest.mark.skipif(lossy_encoder.encoder_missing("aac") is not None, reason="no aac")

# ------------------------------------------------------------------ a local LRCLIB stub


class Stub:
    """``get`` answers from ``exact`` (keyed by track name), ``search`` from ``found``."""

    def __init__(self) -> None:
        self.exact: dict[str, dict] = {}
        self.found: dict[str, list[dict]] = {}
        self.fail: set[str] = set()  # track names answered with HTTP 500
        self.requests: list[tuple[str, dict[str, str], str]] = []
        stub = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:  # noqa: D102
                pass

            def do_GET(self) -> None:  # noqa: N802
                u = urlsplit(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                stub.requests.append((u.path, q, self.headers.get("User-Agent", "")))
                name = q.get("track_name", "")
                code, body = 404, b"{}"
                if name in stub.fail:
                    code = 500
                elif u.path == "/api/get" and name in stub.exact:
                    code, body = 200, json.dumps(stub.exact[name]).encode()
                elif u.path == "/api/search":
                    code, body = 200, json.dumps(stub.found.get(name, [])).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stub():
    s = Stub()
    ly.clear_cache()
    yield s
    s.close()


def rec(**kw) -> dict:
    return {"id": 1, "trackName": "x", "artistName": "a", "albumName": "al", "duration": 180,
            "instrumental": False, "plainLyrics": None, "syncedLyrics": None, **kw}


def call(stub: Stub, title="Song", artist="Art", album="Alb", duration=180):
    return fetch_lyrics(stub.url, "9.9.9", artist, title, album, duration)


# ------------------------------------------------------------------ client


def test_exact_hit_with_plain_and_synced(stub):
    stub.exact["Song"] = rec(plainLyrics="Hello there\nGeneral", syncedLyrics=SYNCED)
    r = call(stub)
    assert (r.status, r.plain, r.synced) == ("found", "Hello there\nGeneral", SYNCED.strip())
    path, q, agent = stub.requests[0]
    assert path == "/api/get" and q == {
        "artist_name": "Art", "track_name": "Song", "album_name": "Alb", "duration": "180"}
    assert agent == "FlacFlow/9.9.9"  # name and version only, no URL, nothing personal
    call(stub)  # cached: the service is not asked again
    assert len(stub.requests) == 1


def test_synced_only_gets_a_plain_text_without_stamps(stub):
    stub.exact["Song"] = rec(syncedLyrics=SYNCED)
    r = call(stub)
    assert r.plain == "Hello there\nGeneral" and r.synced == SYNCED.strip()
    assert plain_from_synced("[01:02.345][01:03]a\n[00:09]b") == "a\nb"


def test_404_falls_back_to_search_within_two_seconds(stub):
    stub.found["Song"] = [
        rec(id=1, duration=190, syncedLyrics="[00:01.00]far"),  # too far
        rec(id=2, duration=181, plainLyrics="plain only", albumName="Alb"),
        rec(id=3, duration=179, syncedLyrics="[00:01.00]synced", plainLyrics="synced", albumName="Other"),
        rec(id=4, duration=182, syncedLyrics="[00:01.00]synced same album", albumName="Alb"),
    ]
    r = call(stub)
    # synced beats plain; of the synced ones within ±2 s the same album wins
    assert r.status == "found" and r.synced == "[00:01.00]synced same album"
    assert [p for p, _, _ in stub.requests] == ["/api/get", "/api/search"]
    assert stub.requests[1][1] == {"track_name": "Song", "artist_name": "Art"}


def test_search_without_a_close_candidate_is_not_found(stub):
    stub.found["Song"] = [rec(duration=250, plainLyrics="x")]
    assert call(stub).status == "not_found"
    assert call(stub, title="Nothing").status == "not_found"


def test_instrumental_and_empty_record(stub):
    stub.exact["Song"] = rec(instrumental=True)
    stub.exact["Empty"] = rec()
    assert call(stub).status == "instrumental"
    assert call(stub, title="Empty").status == "not_found"


def test_http_error_is_an_error_and_not_cached(stub):
    stub.fail.add("Song")
    r = call(stub)
    assert r.status == "error" and r.error.code == "lyrics.http_error" and r.error.params["status"] == 500
    stub.fail.clear()
    stub.exact["Song"] = rec(plainLyrics="now")
    assert call(stub).status == "found"


def test_unreachable_service_is_an_error():
    ly.clear_cache()
    r = fetch_lyrics("http://127.0.0.1:1", "1", "A", "B", "C", 100)
    assert r.status == "error" and r.error.code == "lyrics.network_error"


# ------------------------------------------------------------------ the job


@pytest.fixture
def lclient(settings: Settings, stub, library):
    s = settings.model_copy(update={"lrclib_url": stub.url})
    app = create_app(s)
    with TestClient(app) as c:
        open_ws(c)
        yield c


def wait_lyrics(client: TestClient, timeout: float = 30) -> dict:
    def done():
        st = client.get("/api/lyrics/status").json()
        return st if not st["running"] and st["last"] is not None else None

    return wait_until(done, timeout, 0.02, "the lyrics job")


def _title(tags: dict) -> str:
    return next(v[0] for k, v in tags.items() if k.upper() == "TITLE")


def all_tags(client: TestClient) -> dict[str, dict]:
    return {_title(t["tags"]): t["tags"] for t in client.get("/api/tracks").json()["tracks"]}


def track_ids(client: TestClient) -> dict[str, int]:
    return {_title(t["tags"]): t["id"] for t in client.get("/api/tracks").json()["tracks"]}


def fetch(client: TestClient, **body):
    return client.post("/api/lyrics/fetch", json={"scope": "all", **body})


def test_job_stores_one_undoable_changeset(lclient, stub):
    stub.found["T11"] = [rec(duration=0, syncedLyrics=SYNCED, plainLyrics="Hello there\nGeneral")]
    stub.found["T12"] = [rec(duration=0, instrumental=True)]
    stub.found["x11"] = [rec(duration=0, plainLyrics="plain only")]
    stub.fail.add("x12")
    before = len(lclient.get("/api/history").json()["items"])
    r = fetch(lclient)
    assert r.status_code == 202 and r.json()["total"] == 11
    last = wait_lyrics(lclient)["last"]
    assert last["summary"] == {
        "found": 2, "synced": 1, "instrumental": 1, "not_found": 7, "errors": 1, "skipped_existing": 0}
    tg = all_tags(lclient)
    assert tg["T11"]["LYRICS"] == ["Hello there\nGeneral"] and tg["T11"]["SYNCEDLYRICS"] == [SYNCED.strip()]
    assert tg["x11"]["LYRICS"] == ["plain only"] and "SYNCEDLYRICS" not in tg["x11"]
    assert "LYRICS" not in tg["T12"]  # instrumental: nothing written
    hist = lclient.get("/api/history").json()["items"]
    assert len(hist) == before + 1  # ONE changeset for all the tracks
    assert hist[-1]["kind"] == "bulk" and "LRCLIB" in hist[-1]["label"]
    assert lclient.post("/api/workspace/undo").status_code == 200
    tg = all_tags(lclient)
    assert all("LYRICS" not in t and "SYNCEDLYRICS" not in t for t in tg.values())


def test_existing_lyrics_are_skipped_unless_overwrite(lclient, stub):
    ids = track_ids(lclient)
    r = lclient.post("/api/tracks/edit", json={"items": [
        {"track_id": ids["T11"], "ops": [{"op": "set", "key": "LYRICS", "values": ["mine"]},
                                           {"op": "set", "key": "SYNCEDLYRICS", "values": ["[00:00.00]old"]}]}]})
    assert r.status_code == 200
    stub.found["T11"] = [rec(duration=0, plainLyrics="theirs")]
    assert fetch(lclient, scope="tracks", track_ids=[ids["T11"]]).status_code == 202
    last = wait_lyrics(lclient)["last"]
    assert last["summary"]["skipped_existing"] == 1 and last["summary"]["found"] == 0
    assert all_tags(lclient)["T11"]["LYRICS"] == ["mine"]
    assert fetch(lclient, scope="tracks", track_ids=[ids["T11"]], overwrite=True).status_code == 202
    last = wait_lyrics(lclient)["last"]
    assert last["summary"]["found"] == 1
    t = all_tags(lclient)["T11"]
    assert t["LYRICS"] == ["theirs"] and "SYNCEDLYRICS" not in t  # the stale synced text is dropped


def test_scope_albums_and_errors(lclient, stub):
    night = album_id(lclient, "Night")
    assert fetch(lclient, scope="albums", album_ids=[night]).json()["total"] == 4
    wait_lyrics(lclient)
    assert fetch(lclient, scope="albums").status_code == 400
    assert fetch(lclient, scope="tracks", track_ids=[999999]).status_code == 404
    # a changeset is written only when something was found
    assert lclient.post("/api/lyrics/cancel").json() == {"cancelling": False}


def test_exact_get_is_used_when_the_track_has_a_duration(lclient, stub):
    with Session(lclient.app.state.engine) as s:
        for t in s.exec(select(Track)).all():
            t.duration = 180.0
            s.add(t)
        s.commit()
    stub.exact["T11"] = rec(plainLyrics="exact")
    ids = track_ids(lclient)
    fetch(lclient, scope="tracks", track_ids=[ids["T11"]])
    wait_lyrics(lclient)
    assert stub.requests[0][0] == "/api/get" and stub.requests[0][1]["duration"] == "180"
    assert all_tags(lclient)["T11"]["LYRICS"] == ["exact"]


def test_refused_while_an_export_runs(lclient, monkeypatch):
    monkeypatch.setattr(lclient.app.state.exporter, "is_running", lambda: True)
    r = fetch(lclient)
    assert r.status_code == 409
    assert r.json(raw=True)["detail"]["code"] == "lyrics.export_running"


# ------------------------------------------------------------------ whitelist


def test_seeded_whitelist_keeps_lyrics(client):
    wl = next(r for r in client.get("/api/providers").json()["common"] if r["type"] == "tag_whitelist")
    assert set(LYRICS_TAGS) <= set(wl["params"]["tags"])


def test_migration_0024_adds_and_removes_lyrics_tags(tmp_path):
    from alembic import command
    from sqlalchemy import text

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0023")
        for params in ({"tags": ["TITLE", "lyrics"]}, {"tags": ["TITLE"]}, {"other": 1}):
            conn.execute(text("INSERT INTO rule (pipeline, position, type, params, enabled) "
                              "VALUES ('common', 0, :t, :p, 1)"),
                         {"t": "tag_whitelist", "p": json.dumps(params)})
    run_migrations(engine)
    with Session(engine) as s:
        got = [r.params for r in s.exec(select(Rule)).all()]
    intl = ["ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL"]  # (0027 runs too: run_migrations = head)
    assert got[0]["tags"] == ["TITLE", "lyrics", "SYNCEDLYRICS", *intl]  # case-insensitive: not added twice
    assert got[1]["tags"] == ["TITLE", "LYRICS", "SYNCEDLYRICS", *intl]
    assert {k: v for k, v in got[2].items() if k != "from_schema"} == {"other": 1}  # (0029 marks the Common rules as following the schema)
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0023")
    with Session(engine) as s:
        assert [r.params for r in s.exec(select(Rule)).all()][:2] == [{"tags": ["TITLE"]}, {"tags": ["TITLE"]}]


# ------------------------------------------------------------------ export


def set_lyrics(client: TestClient, titles: list[str], synced: str | None = SYNCED.strip()) -> None:
    ids = track_ids(client)
    ops = [{"op": "set", "key": "LYRICS", "values": ["plain text"]}]
    if synced:
        ops.append({"op": "set", "key": "SYNCEDLYRICS", "values": [synced]})
    r = client.post("/api/tracks/edit", json={"items": [{"track_id": ids[t], "ops": ops} for t in titles]})
    assert r.status_code == 200, r.text


def test_lrc_text_is_normalized():
    assert lrc_text({"SYNCEDLYRICS": ["[00:01.00]a  \r\n[00:02.00]b\r\n\r\n"]}) == "[00:01.00]a\n[00:02.00]b\n"
    assert lrc_text({"LYRICS": ["x"]}) == "" and lrc_text({"SYNCEDLYRICS": ["  \n"]}) == ""


def test_export_writes_lrc_and_never_the_synced_tag(client, library, settings):
    open_ws(client)
    set_lyrics(client, ["T11", "T12"])
    set_lyrics(client, ["T21"], synced=None)  # plain only: no .lrc
    prof = put_profile(client)  # lrc is on by default
    night = album_id(client, "Night")
    pl = plan(client, ("flac", "mp3"), [night], profile=prof)
    assert pl["ok"]
    assert sorted((x["destination"], x["path"]) for x in pl["lrcs"]) == [
        ("flac", "Yuki/Night/Disc 1/01. T11.lrc"), ("flac", "Yuki/Night/Disc 1/02. T12.lrc"),
        ("mp3", "Yuki/Night/Disc 1/01. T11.lrc"), ("mp3", "Yuki/Night/Disc 1/02. T12.lrc"),
    ] or len(pl["lrcs"]) == 4
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0 and run["by_kind"]["lrc"]["verified"] == len(pl["lrcs"])
    lrc = next(p for p in settings.export_flac.rglob("01. T11.lrc"))
    assert lrc.read_bytes() == b"[ar: Someone]\n[00:01.00]Hello there\n[00:05.50]General\n"
    assert not list(settings.export_flac.rglob("*T21.lrc"))
    flac = FLAC(next(settings.export_flac.rglob("01. T11.flac")))
    assert flac["LYRICS"] == ["plain text"] and "SYNCEDLYRICS" not in {k.upper() for k in flac}
    mp3 = ID3(next(settings.export_mp3.rglob("01. T11.mp3")))
    assert mp3.getall("USLT")[0].text == "plain text"
    assert all(f.desc.upper() != "SYNCEDLYRICS" for f in mp3.getall("TXXX"))
    with Session(client.app.state.engine) as s:
        assert len(s.exec(select(HistoryFile).where(HistoryFile.kind == "lrc")).all()) == len(pl["lrcs"])
    # a second run skips what is there, and a changed overlay changes the plan token
    again = plan(client, ("flac",), [night], profile=prof)
    assert all(x["exists"] for x in again["lrcs"])
    set_lyrics(client, ["T11"], synced="[00:00.10]changed")
    assert plan(client, ("flac",), [night], profile=prof)["token"] != again["token"]


def test_lrc_option_off_and_no_synced_lyrics(client, library, settings):
    open_ws(client)
    night = album_id(client, "Night")
    prof = put_profile(client, flac={"lrc": False}, mp3={"lrc": True})
    assert plan(client, ("flac", "mp3"), [night], profile=prof)["lrcs"] == []  # nothing has synced lyrics yet
    set_lyrics(client, ["T11"])
    pl = plan(client, ("flac", "mp3"), [night], profile=prof)
    assert [(x["destination"], x["path"]) for x in pl["lrcs"]] == [("mp3", "Yuki/Night/Disc 1/01. T11.lrc")]


def test_lrc_not_written_when_its_track_fails(client, library, settings, monkeypatch):
    from flacflow.core.export import runner

    open_ws(client)
    set_lyrics(client, ["T11"])
    night = album_id(client, "Night")
    prof = put_profile(client)
    pl = plan(client, ("flac",), [night], profile=prof)
    real = runner.write_flac

    def boom(src, dest, *a, **kw):  # noqa: ANN001, ANN002, ANN003
        if dest.name == "01. T11.flac":
            raise OSError("disk")
        return real(src, dest, *a, **kw)

    monkeypatch.setattr(runner, "write_flac", boom)
    run = run_export(client, pl)
    assert run["by_kind"]["lrc"]["skipped"] == 1
    assert not list(settings.export_flac.rglob("*.lrc"))


@needs_opus
@needs_aac
def test_synced_tag_is_not_in_opus_or_mp4_files(client, library, settings):
    open_ws(client)
    set_lyrics(client, ["T11"])
    night = album_id(client, "Night")
    for codec, ext in (("opus", "opus"), ("aac", "m4a")):
        prof = put_profile(client, opus={"enabled": True, "codec": codec})
        pl = plan(client, ("opus",), [night], profile=prof)
        assert pl["ok"], pl
        run = run_export(client, pl, conflict="overwrite")  # (the second codec finds the first .lrc)
        assert run["totals"]["error"] == 0
        assert run["by_kind"]["lrc"]["verified"] == 1
        f = next(settings.export_mp3.rglob(f"01. T11.{ext}"))
        if codec == "opus":
            keys = {k.upper() for k, _ in OggOpus(f).tags}
            assert "LYRICS" in keys and "SYNCEDLYRICS" not in keys
        else:
            atoms = MP4(f).tags
            assert "\xa9lyr" in atoms and not any("SYNCEDLYRICS" in str(k).upper() for k in atoms)


# ------------------------------------------------------------------ restructure


def test_restructure_moves_the_lrc_with_its_track(client, root, make_flac):  # noqa: F811
    make_album(root, make_flac)
    (root / "old" / "1.lrc").write_text("[00:01.00]a\n", encoding="utf-8")
    (root / "old" / "2.lrc").write_text("[00:01.00]b\n", encoding="utf-8")
    assert run(client, root).status_code == 202
    rep = wait_job(client)
    found = rels(root)
    assert {"Rina/Blue/01 T1.lrc", "Rina/Blue/02 T2.lrc"} <= found
    assert not any(r.endswith(".lrc") and r.startswith("old/") for r in found)
    assert (root / "Rina/Blue/01 T1.lrc").read_text(encoding="utf-8") == "[00:01.00]a\n"
    assert sum(1 for f in rep["files"] if f["kind"] == "lrc" and f["status"] == "moved") == 2



def test_synced_lyrics_alone_are_protected(lclient, stub):
    tid = track_ids(lclient)["T11"]
    stub.found["T11"] = [rec(duration=0, plainLyrics="new")]
    item = {"track_id": tid, "ops": [{"op": "set", "key": "SYNCEDLYRICS", "values": [SYNCED.strip()]}]}
    assert lclient.post("/api/tracks/edit", json={"items": [item]}).status_code == 200
    assert fetch(lclient, scope="tracks", track_ids=[tid]).status_code == 202
    assert wait_lyrics(lclient)["last"]["summary"]["skipped_existing"] == 1
    assert all_tags(lclient)["T11"]["SYNCEDLYRICS"] == [SYNCED.strip()]


def test_empty_and_instrumental_results_cannot_hide_actual_lyrics(stub):
    stub.found["Song"] = [rec(duration=180), rec(duration=180, instrumental=True),
                          rec(duration=180, plainLyrics="lyrics")]
    assert call(stub).plain == "lyrics"


def test_lyrics_recheck_at_save_respects_concurrent_edit(lclient, monkeypatch):
    from flacflow.core import lyrics_job

    tid = track_ids(lclient)["T11"]
    started = threading.Event()
    release = threading.Event()

    def lookup(*args):
        started.set()
        release.wait(5)
        return ly.Lyrics("found", "theirs")

    monkeypatch.setattr(lyrics_job, "fetch_lyrics", lookup)
    assert fetch(lclient, scope="tracks", track_ids=[tid]).status_code == 202
    try:
        assert started.wait(3)
        item = {"track_id": tid, "ops": [{"op": "set", "key": "SYNCEDLYRICS", "values": [SYNCED.strip()]}]}
        assert lclient.post("/api/tracks/edit", json={"items": [item]}).status_code == 200
    finally:
        release.set()
    last = wait_lyrics(lclient)["last"]
    assert last["summary"]["skipped_existing"] == 1 and last["summary"]["found"] == 0
    assert last["changeset"] is None and not last["error"]
    assert all_tags(lclient)["T11"]["SYNCEDLYRICS"] == [SYNCED.strip()]
