"""International titles (DESIGN 18.10): detection, lookup engine, apply, pipeline, whitelist, export composition.

The HTTP fixture serves recorded MusicBrainz responses and hand-written release and Discogs fixtures.
Recorded Japanese tracklists supply the local tags for RADWIMPS, Toaka, and Uchu Conbini.
"""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from sqlmodel import Session, select
from test_cleanup import album_id, open_ws
from test_export import plan, run_export
from test_export_opus_aac_playlists import put_profile
from test_lyrics import needs_aac, needs_opus

from flacflow.core import cover_search as cs_
from flacflow.core import intl_titles as it
from flacflow.core import tags as T
from flacflow.core.intl_compose import DEFAULT_FORMAT, compose_tags, export_tags, validate_format
from flacflow.core.online import http as oh
from flacflow.core.rules.base import AlbumContext, TrackState
from flacflow.core.scripts import has_cjk, intl_finding, is_latin_script
from flacflow.core.template import TemplateContext
from flacflow.db.models import Rule, Track

REAL: dict[str, Any] = json.loads((Path(__file__).parent / "data" / "intl_real.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ a fake network


class Net:
    """Replacement of the online HTTP layer: routes by host, records every request."""

    def __init__(self, *routes: Any) -> None:
        self.routes = list(routes)
        self.calls: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.fail: dict[str, Any] = {}  # host -> exception (or a list of them, popped one per call)

    def __call__(self, url: str, headers: dict[str, str]) -> bytes:
        self.calls.append(url)
        self.headers.append(headers)
        host = urlsplit(url).netloc
        err = self.fail.get(host)
        if isinstance(err, list):
            err = err.pop(0) if err else None
        if err is not None:
            raise err
        for route in self.routes:
            out = route(url)
            if out is not None:
                return json.dumps(out, ensure_ascii=False).encode()
        raise urllib.error.HTTPError(url, 404, "not found", {}, None)  # type: ignore[arg-type]

    def hosts(self, host: str) -> list[str]:
        return [c for c in self.calls if urlsplit(c).netloc == host]


def _q(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


MB_ARTISTS = {"十明": "mb_toaka", "宇宙コンビニ": "mb_uchu", "RADWIMPS": "mb_rad"}


def musicbrainz(url: str) -> Any:
    u = urlsplit(url)
    if u.netloc != "musicbrainz.org":
        return None
    q = _q(url)
    if u.path.endswith("/artist"):
        name = q["query"].split('"')[1]
        return REAL[MB_ARTISTS[name]] if name in MB_ARTISTS else {"artists": []}
    if u.path.endswith("/release"):
        return REAL["mb_rad_release"] if "君の名は。" in q.get("query", "") else {"releases": []}
    if u.path.rsplit("/", 1)[-1] in (
        "db4ef117-ba81-435a-b1a6-e395998c10b8", "2b2f2c00-e8e7-4999-a6a2-2832b604ed9b",
    ):
        return REAL["mb_rad_release_lookup"]
    return None


@pytest.fixture(autouse=True)
def _quiet_network(monkeypatch: pytest.MonkeyPatch):
    it.clear_cache()
    monkeypatch.setattr(cs_, "MB_MIN_INTERVAL", 0.0)
    monkeypatch.setattr(oh, "_sleep", lambda s: None)
    # the real thing must never be reached: unknown calls fail loudly
    monkeypatch.setattr(oh, "_open", Net())
    yield
    it.clear_cache()


def use(monkeypatch: pytest.MonkeyPatch, *routes: Any) -> Net:
    net = Net(*routes)
    monkeypatch.setattr(oh, "_open", net)
    return net


def album_from(songs_key: str, artist: str, album: str, date: str) -> tuple[it.AlbumIn, dict[int, T.Tags]]:
    """A local album based on a recorded Japanese tracklist."""
    rows = REAL[songs_key]["results"][1:]
    tracks = [
        it.TrackIn(i, r.get("discNumber") or 1, r["trackNumber"], r["trackTimeMillis"] / 1000.0, r["trackName"])
        for i, r in enumerate(rows, start=1)
    ]
    tags = {
        t.id: {"ARTIST": [artist], "ALBUMARTIST": [artist], "ALBUM": [album], "TITLE": [t.title]} for t in tracks
    }
    return it.AlbumIn(artist, artist, album, date, tracks), tags


def field(res: dict[str, Any], tag: str, current: str) -> dict[str, Any]:
    return next(f for f in res["fields"] if f["tag"] == tag and f["current"] == current)


def values(f: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    return [(c["value"], c["source"], c["kind"], c["confidence"]) for c in f["candidates"]]


def go(album: it.AlbumIn, tags: dict[int, T.Tags], token: str = "", **kw: Any) -> dict[str, Any]:
    return it.search(album, tags, "9.9.9", token=token, **kw)


# ------------------------------------------------------------------ detection


def test_has_cjk_and_latin_script():
    assert has_cjk("君の名は。") and has_cjk("ひらがな") and has_cjk("カタカナ") and has_cjk("한글") and has_cjk("a 宇 b")
    assert not has_cjk("Café Ünïcode") and not has_cjk("Привет") and not has_cjk("") and not has_cjk(None)
    assert is_latin_script("Uchū Konbini") and is_latin_script("Recipe of revolution (2)") and is_latin_script("Ünï")
    assert not is_latin_script("宇宙") and not is_latin_script("Mix 宇宙") and not is_latin_script("123") and not is_latin_script("Привет")


def test_intl_finding_shape_and_rules():
    tr = [{"ARTIST": ["RADWIMPS"], "ALBUM": ["君の名は。"], "TITLE": ["夢灯籠"]}]
    f = intl_finding(tr)
    assert f is not None
    assert f["key"] == "intl_titles" and f["tier"] == "note"
    assert f["message"]["code"] == "intl.finding"
    assert f["action"] == {"type": "review", "review_kind": "intl_titles", "label": f["action"]["label"]}
    assert f["action"]["label"]["code"] == "intl.review_label"
    assert intl_finding([{"ARTIST": ["Plain"], "ALBUM": ["Latin"], "TITLE": ["Only"]}]) is None
    assert intl_finding([]) is None
    # one field with an international value is done; another without it still counts
    done = {"ALBUM": ["君の名は。"], "ALBUM_INTL": ["Your Name."]}
    assert intl_finding([done]) is None
    assert intl_finding([{**done, "TITLE": ["夢灯籠"]}]) is not None
    # objects with ``current_tags`` (the Track rows) work too
    class Row:
        current_tags = {"albumartist": ["宇宙コンビニ"]}
    assert intl_finding([Row()]) is not None
    assert intl_finding([{"ARTIST": ["RADWIMPS"], "COMMENT": ["君の名は。"]}]) is None  # only the four fields count


def test_finding_is_not_part_of_the_lookup_pipeline(monkeypatch):
    net = use(monkeypatch)
    intl_finding([{"TITLE": ["夢灯籠"]}])
    assert net.calls == []  # detection is offline


# ------------------------------------------------------------------ matching rules


def test_date_and_confidence_rules():
    assert it.date_matches("2016-08-24", "2016-08-24T07:00:00Z") and it.date_matches("2016-08-24", "2016-08-23")
    assert not it.date_matches("2016-08-24", "2016-08-26") and not it.date_matches("2016-08-24", "")
    assert it.date_matches("2016", "2016-12-27") and not it.date_matches("2016", "2017-01-01")
    al = it.AlbumIn("a", "a", "b", "2016-08-24", [it.TrackIn(i, 1, i, None, "t") for i in range(1, 4)])
    assert it.confidence(al, "2016-08-24T07:00:00Z", 3) == "low"
    assert it.confidence(al, "2016-08-24", 9) == "low" and it.confidence(al, "2020-01-01", 3) == "low"
    assert it.confidence(al, "2020-01-01", 9) is None and it.confidence(al, None, None) is None
    yearly = it.AlbumIn("a", "a", "b", "2016", al.tracks)
    assert it.confidence(yearly, "2016-12-31", 3, title="b") == "full"  # only a year known: the year decides


def test_tracks_match_by_number_then_duration():
    local = [it.TrackIn(1, 1, 1, 100.0, "a"), it.TrackIn(2, 1, 9, 200.0, "b"), it.TrackIn(3, 2, 1, 300.0, "c")]
    remote = [
        it.RemoteTrack(1, 1, 99.0, "A"), it.RemoteTrack(2, 1, 301.5, "C"),
        it.RemoteTrack(1, 5, 201.0, "B"),  # no number 9: found by its duration, within 2 s
    ]
    got = {tid: r.title for tid, r in it.match_tracks(local, remote).items()}
    assert got == {1: "A", 2: "B", 3: "C"}
    assert it.match_tracks([it.TrackIn(1, 1, None, 100.0, "a")], [it.RemoteTrack(1, 1, 110.0, "X")]) == {}  # too far


# ------------------------------------------------------------------ the owner's three examples


def test_radwimps_musicbrainz_release_and_recording_aliases(monkeypatch):
    net = use(monkeypatch, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    res = go(album, tags)
    assert res["errors"] == [] and res["sources"] == {"discogs": "not_configured"}
    releases = res["release_candidates"]
    assert res["chosen"] == "musicbrainz:db4ef117-ba81-435a-b1a6-e395998c10b8"
    assert {r["source"] for r in releases} == {"musicbrainz"}
    assert {r["confidence"] for r in releases} == {"full", "low"}
    assert releases[0]["tracks"] == 27 and releases[0]["title"] == "君の名は。"
    album_row = field(res, "ALBUM", "君の名は。")
    assert values(album_row) == [
        ("Kimi no Na wa.", "musicbrainz", "alias", "full"),
        ("Your Name", "musicbrainz", "alias", "full"),
    ]
    assert album_row["recommended"] == 0
    t1 = field(res, "TITLE", "夢灯籠")
    assert values(t1) == [("Yumetourou", "musicbrainz", "alias", "full")]
    # The 2.479 second difference is within 5% of the recorded local track.
    assert t1["recommended"] == 0 and t1["track_ids"] == [1] and t1["intl_tag"] == "TITLE_INTL"
    assert len([f for f in res["fields"] if f["tag"] == "TITLE"]) == 27
    assert field(res, "ARTIST", "RADWIMPS")["candidates"] == []
    assert field(res, "ALBUMARTIST", "RADWIMPS")["recommended"] is None
    assert all(h["User-Agent"] == "FlacFlow/9.9.9 ( https://github.com/gianlucameloni/flacflow )" for h in net.headers)
    assert net.calls == net.hosts("musicbrainz.org")


def test_toaka_musicbrainz_artist_aliases_with_no_release(monkeypatch):
    use(monkeypatch, musicbrainz)
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    res = go(album, tags)
    assert res["errors"] == [] and res["chosen"] is None
    artist = field(res, "ARTIST", "十明")
    assert values(artist) == [
        ("Toaka", "musicbrainz", "alias", "full"),
        ("Toaka", "musicbrainz", "sort_name", "full"),
    ]
    assert artist["recommended"] == 0
    titles = [f for f in res["fields"] if f["tag"] == "TITLE" and has_cjk(f["current"])]
    assert titles and all(f["candidates"] == [] and f["recommended"] is None for f in titles)


def discogs(url: str) -> Any:
    u = urlsplit(url)
    if u.netloc != "api.discogs.com":
        return None
    if u.path == "/database/search":
        return {"results": [{"id": 5001, "type": "release", "master_id": 900, "year": 2013, "country": "Japan",
                             "title": "宇宙コンビニ - 染まる音を確認したら"}]}
    if u.path == "/masters/900/versions":
        return {"versions": [{"id": 5001, "country": "Japan"}, {"id": 5002, "country": "US"}]}
    if u.path == "/releases/5002":
        names = ["Pyramid", "8 Films", "Tobira", "Compass", "Strings", "A Man in a Court (English Version)", "Warmth"]
        return {
            "title": "Feel the Dyeing Note", "year": 2013, "country": "US",
            "artists": [{"name": "Uchu Conbini (2)", "anv": "Uchu Conbini"}],
            "tracklist": [{"position": str(i), "title": n, "type_": "track", "duration": ""} for i, n in enumerate(names, 1)]
            + [{"position": "", "title": "Side", "type_": "heading"}],
        }
    return None


def test_uchu_discogs_us_edition_and_musicbrainz_sort_name(monkeypatch):
    net = use(monkeypatch, musicbrainz, discogs)
    album, tags = album_from("uchu_songs_jp", "宇宙コンビニ", "染まる音を確認したら", "2013-10-30")
    res = go(album, tags, token="SECRET")
    assert res["errors"] == [] and res["sources"] == {"discogs": "ok"}
    assert {r["source"] for r in res["release_candidates"]} == {"discogs"}
    d = res["release_candidates"][0]
    assert d["id"] == "discogs:5002" and d["title"] == "Feel the Dyeing Note" and d["confidence"] == "full"
    assert d["tracks"] == 7
    assert all(h.get("Authorization") == "Discogs token=SECRET" for c, h in zip(net.calls, net.headers, strict=False) if "discogs" in c)
    assert not any("Authorization" in h for c, h in zip(net.calls, net.headers, strict=False) if "discogs" not in c)
    alb = field(res, "ALBUM", "染まる音を確認したら")
    assert values(alb) == [("Feel the Dyeing Note", "discogs", "translation", "full")]
    artist = field(res, "ARTIST", "宇宙コンビニ")
    assert values(artist)[0] == ("Uchu Conbini", "discogs", "translation", "full")
    assert ("Uchu Conbini", "musicbrainz", "alias", "full") in values(artist)
    assert values(artist)[-1] == ("Uchū Konbini", "musicbrainz", "sort_name", "full")
    assert artist["recommended"] == 0
    t = field(res, "TITLE", "裁判にかけられた男")
    assert values(t) == [("A Man in a Court", "discogs", "translation", "low")] and t["recommended"] is None
    assert t["candidates"][0]["note"]["code"] == "intl.note_version"
    assert field(res, "TITLE", "体温")["recommended"] == 0


def test_discogs_not_configured_makes_no_discogs_call(monkeypatch):
    net = use(monkeypatch, musicbrainz, discogs)
    album, tags = album_from("uchu_songs_jp", "宇宙コンビニ", "染まる音を確認したら", "2013-10-30")
    res = go(album, tags, token="")
    assert res["sources"]["discogs"] == "not_configured" and not net.hosts("api.discogs.com")
    assert all(r["source"] != "discogs" for r in res["release_candidates"])


def test_low_confidence_is_listed_but_never_recommended(monkeypatch):
    use(monkeypatch, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    album.date = "2016-08-24"
    album.tracks = album.tracks[:5]  # 5 tracks: no release has that count, the date alone matches
    res = go(album, tags)
    assert res["release_candidates"] and all(r["confidence"] == "low" for r in res["release_candidates"])
    for f in res["fields"]:
        assert f["recommended"] is None or f["candidates"][f["recommended"]]["confidence"] == "full"
    t1 = field(res, "TITLE", "夢灯籠")
    assert t1["candidates"] and t1["candidates"][0]["confidence"] == "low" and t1["recommended"] is None


def test_release_param_switches_the_matched_release(monkeypatch):
    use(monkeypatch, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    release = "musicbrainz:2b2f2c00-e8e7-4999-a6a2-2832b604ed9b"
    res = go(album, tags, release=release)
    assert res["chosen"] == release
    title = field(res, "ALBUM", "君の名は。")
    first = title["candidates"][0]
    assert first["chosen"] is True and first["confidence"] == "low"
    assert title["recommended"] is None


# ------------------------------------------------------------------ recommendation order


def C(source: str, kind: str, conf: str, value: str = "x") -> it.Cand:
    return it.Cand("ALBUM", value, source, kind, conf, {"code": "d", "params": {}})  # type: ignore[arg-type]


def test_recommendation_follows_the_source_order():
    cands = it.order([
        C("musicbrainz", "transliteration", "full", "d"), C("musicbrainz", "alias", "full", "c"),
        C("discogs", "translation", "full", "b"), C("musicbrainz", "official", "full", "a"),
    ])
    assert [c.value for c in cands] == ["a", "b", "c", "d"] and it.recommend(cands) == 0
    # the first FULL candidate in that order, not the first one
    low_first = it.order([C("musicbrainz", "official", "low", "a"), C("discogs", "translation", "full", "b")])
    assert it.recommend(low_first) == 1
    assert it.recommend(it.order([C("musicbrainz", "official", "low")])) is None and it.recommend([]) is None


def test_a_transliteration_is_never_preferred_to_a_translation():
    only_translit = it.order([C("musicbrainz", "transliteration", "full", "Uchū Konbini")])
    assert it.recommend(only_translit) == 0
    weak_translation = it.order([C("musicbrainz", "transliteration", "full"), C("discogs", "translation", "low", "t")])
    assert it.recommend(weak_translation) is None  # not the transliteration over an (unsure) translation
    assert it.recommend(it.order([C("musicbrainz", "transliteration", "full"), C("musicbrainz", "alias", "full", "y")])) == 0


def test_candidates_are_kept_only_when_different_and_latin():
    assert it.usable("Your Name.", "君の名は。") and not it.usable("君の名は。", "君の名は。") and not it.usable("きみ", "君")
    assert not it.usable("  ", "x") and not it.usable("YOUR NAME", "your name") and not it.usable("Привет", "x")
    assert not it.usable("Café", "Café")  # NFC / NFD of the same text


# ------------------------------------------------------------------ the HTTP layer


def test_results_are_cached_per_query_and_errors_are_not(monkeypatch):
    net = use(monkeypatch, musicbrainz)
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    go(album, tags)
    n = len(net.calls)
    go(album, tags)
    assert len(net.calls) == n  # every query answered from the in-process cache
    it.clear_cache()
    net2 = use(monkeypatch, musicbrainz)
    net2.fail["musicbrainz.org"] = [urllib.error.URLError("flaky")]  # fails once, then works
    first = go(album, tags)
    assert [e["source"] for e in first["errors"]] == ["musicbrainz"]
    second = go(album, tags)
    assert second["errors"] == [] and values(field(second, "ARTIST", "十明"))[0][0] == "Toaka"  # the error was not cached


def test_musicbrainz_busy_is_retried_and_throttled(monkeypatch):
    sleeps: list[float] = []
    gate: list[int] = []
    monkeypatch.setattr(oh, "_sleep", sleeps.append)
    monkeypatch.setattr(cs_, "_throttle_musicbrainz", lambda: gate.append(1))
    net = use(monkeypatch, musicbrainz)
    busy = urllib.error.HTTPError("u", 503, "busy", {}, None)  # type: ignore[arg-type]
    net.fail["musicbrainz.org"] = [busy, busy]
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    res = go(album, tags)
    assert res["errors"] == []
    assert len(sleeps) == 2  # waited before each retry
    assert len(gate) == len(net.hosts("musicbrainz.org"))  # one throttle slot per MusicBrainz request, retries included
    assert values(field(res, "ARTIST", "十明"))[0][1] == "musicbrainz"


def test_musicbrainz_gives_up_after_three_busy_answers(monkeypatch):
    net = use(monkeypatch, musicbrainz)
    busy = urllib.error.HTTPError("u", 503, "busy", {}, None)  # type: ignore[arg-type]
    net.fail["musicbrainz.org"] = [busy] * 50
    net.routes.append(discogs)
    album, tags = album_from("uchu_songs_jp", "宇宙コンビニ", "染まる音を確認したら", "2013-10-30")
    res = go(album, tags, token="T")
    assert [e["source"] for e in res["errors"]] == ["musicbrainz"]
    assert len(net.hosts("musicbrainz.org")) == 6  # three attempts each for the artist and release
    assert res["errors"][0]["error"]["params"]["code"] == 503 and res["chosen"] == "discogs:5002"


def test_discogs_requests_are_limited_to_sixty_a_minute(monkeypatch):
    now = [0.0]
    slept: list[float] = []
    monkeypatch.setattr(oh, "_monotonic", lambda: now[0])
    monkeypatch.setattr(oh, "_sleep", lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
    win = it._Window(60, 60.0)
    for _ in range(60):
        win.wait()
    assert slept == []
    win.wait()  # the 61st inside the same minute waits for the first one to age out
    assert slept == [60.0]


def test_user_agent_has_no_personal_data():
    assert cs_.user_agent("1.2.3") == "FlacFlow/1.2.3 ( https://github.com/gianlucameloni/flacflow )"


# ------------------------------------------------------------------ compose and template variables


def test_compose_format_and_values():
    assert validate_format("{original} / {international}") == "{original} / {international}"
    for bad in ("{original}", "{international}", "x", "", None, "{original}\n{international}"):
        with pytest.raises(ValueError):
            validate_format(bad)
    tags = {"ARTIST": ["宇宙コンビニ", "Same"], "ARTIST_INTL": ["Uchu Conbini", "same"], "TITLE": ["体温"],
            "TITLE_INTL": ["Tenderness"], "ALBUM": ["A"], "ALBUMARTIST_INTL": ["x"], "TRACKNUMBER": ["1"]}
    out = compose_tags(tags, "compose", "{original} ({international})")
    assert out["ARTIST"] == ["宇宙コンビニ (Uchu Conbini)", "same"]  # translations and spellings coexist
    assert out["TITLE"] == ["体温 (Tenderness)"] and out["ALBUM"] == ["A"] and "ALBUMARTIST" not in out
    assert out["TITLE_INTL"] == ["Tenderness"] and out["TRACKNUMBER"] == ["1"]
    assert compose_tags(tags, "off") == tags and compose_tags(tags, "off") is not tags
    assert compose_tags(tags, "compose", "{international} - {original}")["TITLE"] == ["Tenderness - 体温"]
    assert compose_tags({"TITLE": ["a"]}, "compose") == {"TITLE": ["a"]}  # nothing international: nothing changes
    for mode in ("off", "compose"):
        assert export_tags(tags, mode, DEFAULT_FORMAT).keys() == {"ARTIST", "TITLE", "ALBUM", "TRACKNUMBER"}


def test_template_variables():
    tags = {"TITLE": ["体温 (Tenderness)"], "TITLE_INTL": ["Tenderness"], "ARTIST": ["A (B)"]}
    ctx = TemplateContext(tags=tags, orig_tags={"TITLE": ["体温"], "ARTIST": ["A"]})
    d = ctx.derived()
    assert (d["title_intl"], d["title_orig"], d["artist_orig"], d["album_intl"], d["albumartist_orig"]) == (
        "Tenderness", "体温", "A", "", "")
    plain = TemplateContext(tags={"TITLE": ["x"], "TITLE_INTL": ["y"]}).derived()
    assert plain["title_orig"] == "x" and plain["title_intl"] == "y"  # without composition the tags are the originals


# ------------------------------------------------------------------ pipeline rules leave *_INTL alone


def _track(tags: T.Tags) -> TrackState:
    return TrackState(1, "a.flac", "a.flac", "d", None, None, tags, [])


def _ctx(tags: T.Tags) -> AlbumContext:
    return AlbumContext(1, "d", "d", None, [_track(tags)])


INTL_TAGS = {"ARTIST_INTL": ["  Ａ  b "], "ALBUMARTIST_INTL": ["x"], "ALBUM_INTL": ["Ｙ"], "TITLE_INTL": ["tITLE  one"]}


def test_rules_never_modify_intl_tags():
    from flacflow.core.rules import (
        normalize_keys,
        normalize_unicode,
        tag_case,
        tag_replace,
        tag_whitelist,
    )

    base = {"TITLE": ["体温  x"], "JUNK": ["j"], **INTL_TAGS}
    out = tag_whitelist.run(_ctx(base), tag_whitelist.Params(tags=["TITLE"])).tracks[0].tags
    assert set(out) == {"TITLE", *INTL_TAGS}  # the whitelist keeps them even when it does not list them
    out = tag_replace.run(_ctx(base), tag_replace.Params(tags=["*"], find="[a-z]", replace="_")).tracks[0].tags
    assert {k: out[k] for k in INTL_TAGS} == INTL_TAGS and out["JUNK"] == ["_"]
    out = normalize_unicode.run(_ctx(base), normalize_unicode.Params(tags=[], fullwidth=True, spaces=True)).tracks[0].tags
    assert {k: out[k] for k in INTL_TAGS} == INTL_TAGS and out["TITLE"] == ["体温 x"]  # "all tags" skips them
    out = normalize_keys.run(_ctx({"title_intl": ["a"], "Title": ["b"]}), normalize_keys.Params()).tracks[0].tags
    assert out == {"TITLE_INTL": ["a"], "TITLE": ["b"]}  # key spelling normalised, values untouched
    out = tag_case.run(_ctx(base), tag_case.Params(tags=["TITLE"], mode="upper")).tracks[0].tags
    assert {k: out[k] for k in INTL_TAGS} == INTL_TAGS


def test_seeded_common_whitelist_keeps_the_intl_tags(client):
    wl = next(r for r in client.get("/api/providers").json()["common"] if r["type"] == "tag_whitelist")
    assert {"ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL"} <= set(wl["params"]["tags"])


def test_migration_0027_appends_and_removes_the_intl_tags(tmp_path):
    from alembic import command
    from sqlalchemy import text

    from flacflow.db.session import alembic_config, make_engine, run_migrations

    engine = make_engine(tmp_path / "old.db")
    cfg = alembic_config(engine.url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0026")
        for params in ({"tags": ["TITLE", "title_intl"]}, {"tags": ["TITLE"]}, {"other": 1}):
            conn.execute(text("INSERT INTO rule (pipeline, position, type, params, enabled) "
                              "VALUES ('common', 0, :t, :p, 1)"),
                         {"t": "tag_whitelist", "p": json.dumps(params)})
    run_migrations(engine)
    with Session(engine) as s:
        got = [r.params for r in s.exec(select(Rule)).all()]
    assert got[0]["tags"] == ["TITLE", "title_intl", "ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL"]  # not twice
    assert got[1]["tags"] == ["TITLE", "ARTIST_INTL", "ALBUMARTIST_INTL", "ALBUM_INTL", "TITLE_INTL"]
    assert {k: v for k, v in got[2].items() if k != "from_schema"} == {"other": 1}  # (0029 marks the Common rules as following the schema)
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0026")
    with Session(engine) as s:
        rows = [r.params for r in s.exec(select(Rule)).all()]
    assert rows[:2] == [{"tags": ["TITLE"]}, {"tags": ["TITLE"]}]


# ------------------------------------------------------------------ API: lookup and apply


def mb_id(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def mb_release(
    number: int,
    title: str,
    tracks: list[list[tuple[int, str]]],
    *,
    status: str = "Official",
    script: str = "Latn",
    date: str = "2020-05-01",
    group: int | None = None,
) -> dict[str, Any]:
    return {
        "id": mb_id(number), "title": title, "status": status, "text-representation": {"script": script},
        "track-count": sum(len(disc) for disc in tracks), "date": date, "country": "JP",
        "media": [
            {"format": "CD", "position": disc, "tracks": [
                {"position": i, "number": str(i), "title": value, "length": 300,
                 "recording": {"id": mb_id(recording) if recording else None}}
                for i, (recording, value) in enumerate(tracklist, 1)
            ]} for disc, tracklist in enumerate(tracks, 1)
        ],
        "release-group": {"id": mb_id(group)} if group else {},
    }


def mb_releases(
    search: list[dict[str, Any]], variants: list[dict[str, Any]] | None = None, *, broken: frozenset[str] = frozenset()
):
    details = {r["id"]: r for r in [*search, *(variants or [])]}

    def route(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "musicbrainz.org":
            return None
        if u.path.endswith("/artist"):
            return {"artists": [{"name": "ユキ", "aliases": [{"name": "Yuki", "locale": "en"}]}]}
        if u.path.endswith("/release"):
            releases = variants or [] if "release-group" in _q(url) else search
            return {"releases": [{k: v for k, v in r.items() if k != "media"} for r in releases]}
        release_id = u.path.rsplit("/", 1)[-1]
        if release_id in broken:
            raise urllib.error.URLError("variant unavailable")
        return details.get(release_id)

    return route


def test_musicbrainz_latin_tracklists_match_recordings_and_preserve_explicit_choices(monkeypatch):
    album, tags = jyocho_album("2016")
    tags[1]["TITLE_INTL"] = ["My spring title"]
    anchor = mb_release(88, album.album, [list(enumerate(JY_TRACKS, 101))], script="Jpan", date="2016-05-01", group=90)
    anchor["media"][0]["tracks"][1]["recording"]["aliases"] = [{"locale": "en", "name": "Evening Window"}]
    official = mb_release(89, "Happy Becoming", [[(102, "Night Window")], [(101, "Spring Song"), (404, "Other Recording")]])
    community = mb_release(91, "Shiawase ni Narō", [[(101, "Haru no Uta"), (103, "Owari no Asa")]], status="Pseudo-Release")
    other_script = mb_release(92, "Other Script", [[(103, "Wrong Script")]], script="Cyrl")
    bootleg = mb_release(93, "Bootleg", [[(103, "Wrong Status")]], status="Bootleg")
    net = use(monkeypatch, mb_releases([anchor], [other_script, community, official, bootleg, official]))
    result = go(album, tags)

    assert result["errors"] == [] and result["chosen"] == f"musicbrainz:{mb_id(88)}"
    assert len(result["release_candidates"]) == 1
    spring, window, morning = [field(result, "TITLE", t) for t in JY_TRACKS]
    assert spring["current"] == "春の歌" and spring["existing"] == "My spring title"
    assert values(spring) == [
        ("Spring Song", "musicbrainz", "official", "full"), ("Haru no Uta", "musicbrainz", "pseudo_release", "full"),
    ]
    assert spring["recommended"] == window["recommended"] == 0
    assert [c["release"] for c in spring["candidates"]] == [f"musicbrainz:{mb_id(89)}", f"musicbrainz:{mb_id(91)}"]
    assert [c["detail"]["code"] for c in spring["candidates"]] == ["intl.detail_mb_official", "intl.detail_mb_pseudo_release"]
    assert [v[0] for v in values(window)] == ["Night Window", "Evening Window"]
    assert values(morning) == [("Owari no Asa", "musicbrainz", "pseudo_release", "full")]
    assert morning["recommended"] is None
    assert values(field(result, "ALBUM", album.album))[0] == ("Happy Becoming", "musicbrainz", "official", "low")
    assert field(result, "ALBUM", album.album)["recommended"] is None
    assert len(net.calls) == 6 and net.calls == net.hosts("musicbrainz.org")
    browse = next(_q(c) for c in net.calls if "release-group=" in c)
    assert browse == {"release-group": mb_id(90), "fmt": "json", "limit": str(it.MB_BROWSE_LIMIT)}

    picked = go(album, tags, release=f"musicbrainz:{mb_id(88)}")
    assert field(picked, "TITLE", JY_TRACKS[0])["recommended"] is None
    window = field(picked, "TITLE", JY_TRACKS[1])
    assert window["recommended"] == 0 and window["candidates"][0]["chosen"] is True
    assert window["candidates"][0]["value"] == "Evening Window"


def test_musicbrainz_variant_lookup_is_bounded_and_fails_softly(monkeypatch):
    album, tags = jyocho_album("2016")
    anchor = mb_release(88, album.album, [list(enumerate(JY_TRACKS, 101))], script="Jpan", date="2016-05-01", group=90)
    anchor["release-group"]["aliases"] = [{"locale": "en", "name": "Album Alias"}]
    official = [mb_release(i, f"Edition {i}", [[(101, f"Official {i}")]]) for i in range(10, 15)]
    community = [
        mb_release(i, f"Community {i}", [[(102, f"Community Track {i}")]], status="Pseudo-Release")
        for i in range(20, 25)
    ]
    net = use(monkeypatch, mb_releases([anchor], [*official, *community], broken=frozenset({mb_id(10)})))
    res = go(album, tags)

    assert [e["source"] for e in res["errors"]] == ["musicbrainz"]
    lookups = [urlsplit(c).path.rsplit("/", 1)[-1] for c in net.calls if "/release/" in c]
    assert lookups == [mb_id(i) for i in (88, 10, 11, 20, 21)]
    assert [v[0] for v in values(field(res, "TITLE", JY_TRACKS[0]))] == ["Official 11"]
    assert any(v[0] == "Album Alias" for v in values(field(res, "ALBUM", album.album)))


def tiny_mb():
    release = mb_release(77, "Night", [[(1, "One"), (2, "Two")], [(3, "Three"), (4, "Four")]])
    release["artist-credit"] = [{"name": "Yuki"}]
    return mb_releases([release])


def empty_mb(url: str) -> Any:
    if urlsplit(url).netloc != "musicbrainz.org":
        return None
    return {"artists": [], "releases": []}


def tids(client: TestClient, aid: int) -> dict[str, int]:
    return {
        T.get_first(t["tags"], "TITLE") or "": t["id"]
        for t in client.get("/api/tracks").json()["tracks"] if t["album_id"] == aid
    }


def tags_of(client: TestClient, tid: int) -> dict[str, list[str]]:
    return next(t["tags"] for t in client.get("/api/tracks").json()["tracks"] if t["id"] == tid)


def japanese(client: TestClient, aid: int) -> dict[str, int]:
    """The 'Night' album with Japanese artist, album and titles, a date and track numbers."""
    names = {"T11": "一", "T12": "二", "T21": "三", "T22": "四"}
    ids = tids(client, aid)
    items = []
    for old, new in names.items():
        items.append({"track_id": ids[old], "ops": [
            {"op": "set", "key": "TITLE", "values": [new]}, {"op": "set", "key": "ARTIST", "values": ["ユキ"]},
            {"op": "set", "key": "ALBUM", "values": ["夜"]}, {"op": "set", "key": "DATE", "values": ["2020-05-01"]},
        ]})
    assert client.post("/api/tracks/edit", json={"items": items}).status_code == 200
    return {names[k]: v for k, v in ids.items()}


def test_api_lookup_returns_the_documented_shape(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    net = use(monkeypatch, tiny_mb())
    assert net.calls == []  # opening the workspace and editing never touch the network
    r = client.get(f"/api/albums/{aid}/intl-titles")
    assert r.status_code == 200, r.text
    body = r.json(raw=True)
    assert set(body) == {"release_candidates", "chosen", "fields", "errors", "sources", "artist_credits",
                         "saved_release", "review_revision", "unavailable_release"}
    assert body["sources"] == {"discogs": "not_configured"} and body["errors"] == []
    assert body["chosen"] == f"musicbrainz:{mb_id(77)}"
    rel = body["release_candidates"][0]
    assert set(rel) - {"store"} == {
        "source", "id", "title", "artist", "date", "tracks", "confidence", "detail", "country", "formats", "label",
        "catno", "barcode", "discogs_id", "provides", "date_checked", "date_matches",
    }
    assert rel["confidence"] == "full" and rel["formats"] == []
    assert rel["date_checked"] is True and rel["date_matches"] is True
    rows = body["fields"]
    assert [f["tag"] for f in rows] == ["ARTIST", "ALBUM", "TITLE", "TITLE", "TITLE", "TITLE"]  # ALBUMARTIST: none tagged
    title = next(f for f in rows if f["current"] == "三")
    assert title["track_ids"] == [ids["三"]] and title["candidates"][0]["value"] == "Three" and title["recommended"] == 0
    assert set(title["candidates"][0]) == {"value", "source", "kind", "confidence", "detail", "release",
                                          "status", "script", "subject", "track_ref"}
    artist = rows[0]
    assert artist["track_ids"] == sorted(ids.values()) and artist["candidates"][0]["value"] == "Yuki"
    assert net.calls and net.calls == net.hosts("musicbrainz.org")
    # ?release= and ?q= are passed on
    r2 = client.get(f"/api/albums/{aid}/intl-titles", params={"q": "Yuki", "release": f"musicbrainz:{mb_id(77)}"})
    assert r2.status_code == 200 and r2.json(raw=True)["chosen"] == f"musicbrainz:{mb_id(77)}"
    assert client.get("/api/albums/99999/intl-titles").status_code == 404


def test_title_preferences_use_release_evidence_without_preselecting_weak_matches(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    japanese(client, aid)
    original = mb_release(77, "夜", [[(1, "一"), (2, "二")], [(3, "三"), (4, "四")]], group=90, script="Jpan")
    original["text-representation"]["language"] = "jpn"
    romanized = mb_release(78, "Yoru", [[(1, "Ichi"), (2, "Ni")]])
    romanized["text-representation"]["language"] = "jpn"
    international = mb_release(79, "Night", [[(1, "One"), (2, "Two")]])
    international["text-representation"]["language"] = "eng"
    community = mb_release(80, "Yoru", [[(3, "San")]], status="Pseudo-Release")
    community["text-representation"]["language"] = "jpn"
    unknown = mb_release(81, "Unknown", [[(4, "Yon")]], status="Pseudo-Release")
    use(monkeypatch, mb_releases([original], [romanized, international, community, unknown]))
    url = f"/api/albums/{aid}/intl-titles"

    def fields(preference=None):
        if preference:
            assert client.put("/api/settings/general", json={"intl_preference": preference}).status_code == 200
        response = client.get(url)
        assert response.status_code == 200, response.text
        return {f["current"]: f for f in response.json()["fields"] if f["tag"] == "TITLE"}

    automatic = fields()
    assert automatic["一"]["candidates"][0]["value"] == "Ichi"
    assert automatic["一"]["candidates"][0]["romanized"] is True
    assert automatic["三"]["recommended"] is None
    official = fields("prefer_official")
    assert official["一"]["candidates"][official["一"]["recommended"]]["value"] == "One"
    assert "romanized" not in official["一"]["candidates"][0]
    transliteration = fields("prefer_transliteration")
    assert transliteration["一"]["candidates"][transliteration["一"]["recommended"]]["value"] == "Ichi"
    assert transliteration["三"]["candidates"][transliteration["三"]["recommended"]]["value"] == "San"
    assert transliteration["四"]["recommended"] is None
    assert "romanized" not in transliteration["四"]["candidates"][0]

    # A release with mismatching date remains weak, including if the user picks it for review.
    weak = mb_release(82, "Yoru", [[(1, "Ichi"), (2, "Ni")], [(3, "San"), (4, "Yon")]], date="2019-05-01")
    it.clear_cache()
    use(monkeypatch, mb_releases([weak]))
    response = client.get(url, params={"release": f"musicbrainz:{weak['id']}"})
    assert response.status_code == 200, response.text
    picked = field(response.json(), "TITLE", "一")
    assert picked["recommended"] is None
    assert picked["candidates"][0]["confidence"] == "low" and picked["candidates"][0]["chosen"] is True


def test_api_lookup_asks_discogs_only_with_a_token(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    japanese(client, aid)
    net = use(monkeypatch, tiny_mb(), lambda url: {"results": []} if "discogs" in url else None)
    client.get(f"/api/albums/{aid}/intl-titles")
    assert not net.hosts("api.discogs.com")
    assert client.put("/api/settings/general", json={"discogs_token": "tok"}).status_code == 200
    body = client.get(f"/api/albums/{aid}/intl-titles").json(raw=True)
    assert body["sources"] == {"discogs": "ok"} and net.hosts("api.discogs.com")
    assert {h.get("Authorization") for c, h in zip(net.calls, net.headers, strict=False) if "discogs" in c} == {"Discogs token=tok"}


def test_api_apply_writes_intl_tags_as_one_undoable_changeset(client, library):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    before = client.get("/api/workspace").json()
    body = {"edits": [
        {"tag": "ARTIST", "track_ids": sorted(ids.values()), "value": "Yuki", "source": "discogs"},
        {"tag": "album", "track_ids": sorted(ids.values()), "value": "Night", "source": "discogs"},
        {"tag": "TITLE_INTL", "track_ids": [ids["一"]], "value": "One", "source": "musicbrainz"},
        {"tag": "TITLE", "track_ids": [ids["二"]], "value": "Two"},
    ]}
    r = client.post(f"/api/albums/{aid}/intl-titles/apply", json=body)
    assert r.status_code == 200, r.text
    label = r.json(raw=True)["changeset"]["label"]
    label_text = r.json()["changeset"]["label"]
    assert label_text == "Titoli internazionali da Discogs, MusicBrainz (10 tag)"
    assert (label["code"], label["params"]) == ("cs.intl_titles", {"source": "Discogs, MusicBrainz", "n": 10})
    assert r.json()["tags_written"] == 10  # 4 artist + 4 album + 2 titles
    one = tags_of(client, ids["一"])
    assert one["TITLE"] == ["一"] and one["TITLE_INTL"] == ["One"] and one["ARTIST_INTL"] == ["Yuki"]
    assert one["ALBUM_INTL"] == ["Night"] and T.get_values(one, "ARTIST") == ["ユキ"]  # the originals stay
    assert "TITLE_INTL" not in tags_of(client, ids["三"])
    assert client.get("/api/workspace").json()["undo_label"] == label_text  # ONE changeset on top of the edit
    assert client.post("/api/workspace/undo").status_code == 200
    assert client.get("/api/workspace").json()["undo_label"] == before["undo_label"]  # one Undo took it all back
    assert not any(k.endswith("_INTL") for k in tags_of(client, ids["一"]))
    assert client.post("/api/workspace/redo").status_code == 200
    assert tags_of(client, ids["一"])["TITLE_INTL"] == ["One"]
    # an empty value removes the tag; applying nothing new changes nothing
    r = client.post(f"/api/albums/{aid}/intl-titles/apply",
                    json={"edits": [{"tag": "TITLE", "track_ids": [ids["一"]], "value": ""}]})
    assert r.status_code == 200 and "TITLE_INTL" not in tags_of(client, ids["一"])
    r = client.post(f"/api/albums/{aid}/intl-titles/apply",
                    json={"edits": [{"tag": "TITLE", "track_ids": [ids["一"]], "value": ""}]})
    assert r.status_code == 200 and r.json()["changeset"] is None


def test_export_preview_uses_profile_settings_without_writing_edits(client, library):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    tid = ids["一"]
    put_profile(client, flac={"intl_titles": "intl_keep"}, mp3={"intl_titles": "compose_both"})
    put_profile(client, name="FLAC copy", flac={"intl_titles": "intl_keep"}, mp3={"enabled": False})
    assert client.put("/api/settings/general", json={"intl_format": "{international} / {original}"}).status_code == 200
    url = f"/api/albums/{aid}/intl-titles/export-preview"
    body = {"tag": "TITLE", "track_ids": [tid], "edits": [{"tag": "TITLE", "track_ids": [tid], "value": "One"}]}
    result = client.post(url, json=body)
    assert result.status_code == 200, result.text
    destinations = result.json()["destinations"]
    enabled = [row for row in destinations if row["enabled"]]
    assert [(row["profile"], row["label"]) for row in enabled] == [
        ("Standard", "FLAC"), ("Standard", "MP3"), ("FLAC copy", "FLAC"),
    ]
    assert [row["format"] for row in destinations if not row["enabled"]] == ["opus", "flac_lite", "mp3", "opus", "flac_lite"]
    flac, mp3, copy = [row["outputs"] for row in enabled]
    assert flac == copy == [{"tags": {"TITLE": ["One"], "TITLE_ORIGINAL": ["一"]}, "error": None, "track_ids": [tid]}]
    assert mp3 == [{"tags": {"TITLE": ["One / 一"], "TITLE_ORIGINAL": ["一"], "TITLE_INTL": ["One"]},
                    "error": None, "track_ids": [tid]}]
    assert "TITLE_INTL" not in tags_of(client, tid)

    assert client.post("/api/tracks/edit", json={"items": [{"track_id": tid, "ops": [
        {"op": "set", "key": "TITLE_ORIGINAL", "values": ["Existing original"]},
    ]}]}).status_code == 200
    conflicts = client.post(url, json=body).json(raw=True)["destinations"]
    assert len(conflicts) == 8
    for row in conflicts:
        if not row["enabled"]:
            continue
        out = row["outputs"][0]
        assert out["tags"] == {}
        assert out["error"]["code"] == "intl.original_conflict"
    assert tags_of(client, tid)["TITLE_ORIGINAL"] == ["Existing original"]

    other = album_id(client, "Live")
    foreign = next(iter(tids(client, other).values()))
    assert client.post(url, json={**body, "track_ids": [foreign]}).status_code == 400

    # A lossy track restricts the whole album, including the lossless track in this preview.
    with Session(client.app.state.engine) as session:
        other_track = session.get(Track, ids["二"])
        assert other_track is not None
        other_track.lossy = True
        other_track.codec = "mp3"
        session.add(other_track)
        session.commit()
    mixed = client.post(url, json={**body, "edits": []}).json()["destinations"]
    assert [row["format"] for row in mixed if row["outputs"]] == ["mp3", "mp3"]


def test_api_apply_multi_value_artist_by_value(client, library):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    t = ids["一"]
    assert client.post("/api/tracks/edit", json={"items": [{"track_id": t, "ops": [
        {"op": "set", "key": "ARTIST", "values": ["ユキ", "Guest", "宇宙"]}]}]}).status_code == 200
    ok = client.post(f"/api/albums/{aid}/intl-titles/apply", json={"edits": [
        {"tag": "ARTIST", "track_ids": [t], "original": "宇宙", "value": "Space"}]})
    assert ok.status_code == 200
    assert tags_of(client, t)["ARTIST_INTL"] == ["ユキ", "Guest", "Space"]  # value by value, in the same order
    client.post(f"/api/albums/{aid}/intl-titles/apply", json={"edits": [
        {"tag": "ARTIST", "track_ids": [t], "original": "ユキ", "value": "Yuki"}]})
    assert tags_of(client, t)["ARTIST_INTL"] == ["Yuki", "Guest", "Space"]
    client.post(f"/api/albums/{aid}/intl-titles/apply", json={"edits": [
        {"tag": "ARTIST", "track_ids": [t], "original": "宇宙", "value": ""},
        {"tag": "ARTIST", "track_ids": [t], "original": "ユキ", "value": ""}]})
    assert T.find_key(tags_of(client, t), "ARTIST_INTL") is None  # nothing international left: the tag goes away


def test_api_apply_validates_and_refuses_during_an_export(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    other = album_id(client, "Live")
    foreign = next(iter(tids(client, other).values()))
    url = f"/api/albums/{aid}/intl-titles/apply"
    assert client.post(url, json={"edits": [{"tag": "COMMENT", "track_ids": [ids["一"]], "value": "x"}]}).status_code == 400
    assert client.post(url, json={"edits": [{"tag": "TITLE", "track_ids": [foreign], "value": "x"}]}).status_code == 400
    assert client.post(url, json={"edits": []}).status_code == 422
    monkeypatch.setattr(client.app.state.exporter, "is_running", lambda: True)
    r = client.post(url, json={"edits": [{"tag": "TITLE", "track_ids": [ids["一"]], "value": "One"}]})
    assert r.status_code == 409 and r.json(raw=True)["detail"]["code"] == "intl.export_running"
    assert "TITLE_INTL" not in tags_of(client, ids["一"])


@pytest.mark.parametrize("mode", ["off", "compose", "keep", "compose_keep"])
def test_individual_artist_credits_round_trip_and_export(client, library, settings, monkeypatch, mode):
    open_ws(client)
    aid = album_id(client, "Night")
    ids = list(japanese(client, aid).values())
    name = "陣内一真"
    intl = "Kazuma Jinnouchi"
    other = "星野, Inc."
    forward = f"{name}, RADWIMPS"
    reverse = f"RADWIMPS,  {name}"
    group = f"{name}、{other}"
    orig_artists = [[name], [forward], [reverse], [other, name]]
    setup = client.post("/api/tracks/edit", json={"items": [
        {"track_id": tid, "ops": [
            {"op": "set", "key": "ARTIST", "values": original},
            {"op": "set", "key": "ALBUMARTIST", "values": [group, "RADWIMPS"]},
        ]}
        for tid, original in zip(ids, orig_artists, strict=True)
    ]})
    assert setup.status_code == 200, setup.text
    url = f"/api/albums/{aid}/intl-titles"
    edits = [
        {"tag": "ARTIST", "track_ids": [ids[0], ids[3]], "original": name, "credit_separators": [], "value": [intl]},
        {"tag": "ARTIST", "track_ids": [ids[1]], "original": forward, "credit_separators": [1], "value": [intl, ""]},
        {"tag": "ARTIST", "track_ids": [ids[2]], "original": reverse, "credit_separators": [1], "value": ["", intl]},
        {"tag": "ALBUMARTIST", "track_ids": ids, "original": group, "credit_separators": [1], "value": [intl, "Hoshino, Inc."]},
    ]
    use(monkeypatch, tiny_mb())
    raw = client.get(url).json()["artist_credits"]
    assert all(not c["separators"] for c in raw)
    group_credit = next(c for c in raw if c["original"] == group)
    assert group_credit["parts"] == [name, "、", "星野", ", ", "Inc."]

    malformed = {**edits[2], "credit_separators": [2]}
    invalid = client.post(f"{url}/apply", json={"edits": [edits[0], malformed]})
    assert invalid.status_code == 400 and invalid.json(raw=True)["detail"]["code"] == "intl.credit_invalid"
    assert not T.get_values(tags_of(client, ids[0]), "ARTIST_INTL")

    applied = client.post(f"{url}/apply", json={"edits": edits})
    assert applied.status_code == 200 and applied.json()["tags_written"] == 8
    for tid, original, alternate in zip(ids, orig_artists, [[intl], [f"{intl}, RADWIMPS"], [f"RADWIMPS,  {intl}"], [other, intl]], strict=True):
        tags = tags_of(client, tid)
        assert T.get_values(tags, "ARTIST") == original
        assert T.get_values(tags, "ARTIST_INTL") == alternate
        assert T.get_values(tags, "ALBUMARTIST") == [group, "RADWIMPS"]
        assert T.get_values(tags, "ALBUMARTIST_INTL") == [f"{intl}、Hoshino, Inc.", "RADWIMPS"]
        assert not {k.upper() for k in tags} & T.INTL_CREDIT_KEYS.keys()
    saved = client.get(url).json()["artist_credits"]
    assert next(c for c in saved if c["original"] == group)["international"] == [intl, "Hoshino, Inc."]

    whole = {"tag": "ARTIST", "track_ids": [ids[1]], "original": forward, "value": "Whole credit"}
    assert client.post(f"{url}/apply", json={"edits": [whole]}).status_code == 200
    assert T.get_values(tags_of(client, ids[1]), "ARTIST_INTL") == ["Whole credit"]
    assert next(c for c in client.get(url).json()["artist_credits"] if c["original"] == forward)["separators"] == []
    assert client.post("/api/workspace/undo").status_code == 200  # restore the individual credit
    assert client.post("/api/workspace/undo").status_code == 200  # undo the entire individual-name edit
    assert client.get(url).json()["artist_credits"] == raw
    assert client.post("/api/workspace/redo").status_code == 200
    assert client.get(url).json()["artist_credits"] == saved

    profile = put_profile(client, flac={"template": STD, "intl_titles": mode})
    export = plan(client, ("flac",), [aid], profile=profile)
    assert export["ok"], export
    assert run_export(client, export)["totals"]["error"] == 0
    composed = mode in ("compose", "compose_keep")
    name_out = f"{name} ({intl})" if composed else name
    other_out = f"{other} (Hoshino, Inc.)" if composed else other
    for title, credit, members, tid in zip(
        ("一", "二", "三", "四"),
        (name_out, f"{name_out}, RADWIMPS", f"RADWIMPS,  {name_out}", f"{other}, {name_out}"),
        ([], [name_out, "RADWIMPS"], ["RADWIMPS", name_out], [other, name_out]), ids,
        strict=True,
    ):
        audio = flac_of(settings.export_flac, f"{title}.flac")
        assert audio["ARTIST"] == [credit] and audio.get("ARTISTS", []) == members
        assert audio["ALBUMARTIST"] == [f"{name_out}、{other_out}, RADWIMPS"]
        assert audio["ALBUMARTISTS"] == [name_out, other_out, "RADWIMPS"]
        for key in ("ARTIST_INTL", "ALBUMARTIST_INTL"):
            if mode in ("keep", "compose_keep"):
                assert audio[key] == T.get_values(tags_of(client, tid), key)
            else:
                assert key not in audio
        assert not {k.upper() for k in audio} & T.INTL_CREDIT_KEYS.keys()


def test_messages_exist_in_both_languages():
    from flacflow.i18n import CATALOGS, Msg, render

    codes = ["intl.finding", "intl.review_label", "intl.format_invalid", "intl.token_invalid", "intl.export_running",
             "intl.tag_invalid", "intl.track_not_in_album", "intl.note_version", "intl.source_manual", "intl.detail",
             "intl.detail_no_year", "intl.detail_bare", "intl.detail_mb_alias", "intl.detail_mb_sort",
             "intl.detail_mb_official", "intl.detail_mb_pseudo_release", "cs.intl_titles"]
    for c in codes:
        assert c in CATALOGS["it"] and c in CATALOGS["en"], c
    m = Msg("cs.intl_titles", source="MusicBrainz", n=1)
    assert "1 tag" in render(m, "en") and "(1 tag)" in render(m, "it")
    assert render(Msg("intl.detail", where="MusicBrainz", year="2016", n=27), "en") == "MusicBrainz · 2016 · 27 tracks"
    assert render(Msg("intl.detail", where="MusicBrainz", year="2016", n=27), "it") == "MusicBrainz · 2016 · 27 tracce"


# ------------------------------------------------------------------ settings


def test_general_settings_format_and_token(client, monkeypatch):
    g = client.get("/api/settings/general").json()
    assert g["intl_format"] == "{original} ({international})" == g["default_intl_format"]
    assert g["discogs_token"] == "none"
    assert client.put("/api/settings/general", json={"intl_format": "{original}"}).status_code == 400
    assert client.put("/api/settings/general", json={"intl_format": "{international}"}).status_code == 400
    assert client.put("/api/settings/general", json={"discogs_token": "a b"}).status_code == 400
    r = client.put("/api/settings/general", json={"intl_format": "{original} / {international}", "discogs_token": " tok123 "})
    assert r.status_code == 200
    g = r.json()
    assert g["intl_format"] == "{original} / {international}" and g["discogs_token"] == "setting"
    assert "tok123" not in json.dumps(g)  # write-only
    assert "tok123" not in json.dumps(client.get("/api/settings/general").json())
    # the settings file carries the format, never the token (not even with secrets)
    for flag in ("false", "true"):
        doc = client.get(f"/api/settings/file?include_secrets={flag}").text
        assert "tok123" not in doc
        # The schema can list public release ID tags. No other Discogs setting belongs here.
        public = doc.lower().replace('"discogs_release_id"', "").replace('"discogs_releaseid"', "")
        assert "discogs" not in public
    assert json.loads(client.get("/api/settings/file").text)["general"]["intl_format"] == "{original} / {international}"
    # the environment wins and is reported as such
    monkeypatch.setenv("FLACFLOW_DISCOGS_TOKEN", "fromenv")
    assert client.get("/api/settings/general").json()["discogs_token"] == "env"
    from flacflow.core import general

    with Session(client.app.state.engine) as s:
        assert general.discogs_token(s) == ("fromenv", "env")
    monkeypatch.delenv("FLACFLOW_DISCOGS_TOKEN")
    assert client.put("/api/settings/general", json={"discogs_token": ""}).json()["discogs_token"] == "none"
    # round trip through the settings file
    doc = json.loads(client.get("/api/settings/file").text)
    doc["general"]["intl_format"] = "{original} [{international}]"
    pv = client.post("/api/settings/file/import", json={"document": doc, "mode": "merge"})
    assert pv.status_code == 200 and client.get("/api/settings/general").json()["intl_format"] == "{original} [{international}]"
    doc["general"]["intl_format"] = "nope"
    assert client.post("/api/settings/file/preview", json={"document": doc, "mode": "merge"}).json()["valid"] is False


def test_export_profile_option_default_and_validation(client):
    prof = client.get("/api/export-profiles").json()[0]
    for dest in ("flac", "mp3", "opus", "flac_lite"):
        assert prof[dest]["intl_titles"] == "compose"
    r = client.put(f"/api/export-profiles/{prof['id']}", json={
        "name": prof["name"], "flac": {**prof["flac"], "intl_titles": "sometimes"}, "mp3": prof["mp3"], "opus": prof["opus"]})
    assert r.status_code == 422


# ------------------------------------------------------------------ export composition


STD = "{albumartist|artist}/{album}/{track:02}. {title}"


def intl_album(client: TestClient) -> tuple[int, dict[str, int]]:
    aid = album_id(client, "Night")
    ids = japanese(client, aid)
    every = sorted(ids.values())
    r = client.post(f"/api/albums/{aid}/intl-titles/apply", json={"edits": [
        {"tag": "ARTIST", "track_ids": every, "value": "Yuki"},
        {"tag": "ALBUM", "track_ids": every, "value": "Night"},
        {"tag": "TITLE", "track_ids": [ids["一"]], "value": "One"},
        {"tag": "TITLE", "track_ids": [ids["二"]], "value": "二"},  # equal to the original: not appended
    ]})
    assert r.status_code == 200, r.text
    return aid, ids


def flac_of(root: Path, stem: str) -> FLAC:
    return FLAC(next(p for p in root.rglob("*.flac") if p.name.endswith(stem)))


def test_export_off_and_compose_omit_intl_tags(client, library, settings):
    open_ws(client)
    aid, ids = intl_album(client)
    prof = put_profile(client, flac={"template": STD, "intl_titles": "compose"},
                       mp3={"template": STD, "intl_titles": "off"})
    pl = plan(client, ("flac", "mp3"), [aid], profile=prof)
    assert pl["ok"], pl
    paths = {(i["destination"], i["path"]) for i in pl["items"]}
    assert ("flac", "ユキ (Yuki)/夜 (Night)/01. 一 (One).flac") in paths  # composed title, artist and album in the path
    assert ("flac", "ユキ (Yuki)/夜 (Night)/02. 二.flac") in paths  # same as its original: unchanged
    assert ("mp3", "ユキ/夜/01. 一.mp3") in paths  # "off": the originals
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0 and run["totals"]["verified"] >= 8  # verification passes with the composed tags
    f = flac_of(settings.export_flac, "01. 一 (One).flac")
    assert f["TITLE"] == ["一 (One)"] and f["ARTIST"] == ["ユキ (Yuki)"] and f["ALBUM"] == ["夜 (Night)"]
    assert not any(k.upper().endswith("_INTL") for k in f)
    assert flac_of(settings.export_flac, "02. 二.flac")["TITLE"] == ["二"]
    mp3 = ID3(next(settings.export_mp3.rglob("01. 一.mp3")))
    assert str(mp3["TIT2"]) == "一" and str(mp3["TPE1"]) == "ユキ"
    assert not any("INTL" in f.desc.upper() for f in mp3.getall("TXXX"))
    # the source overlay still has the originals
    assert tags_of(client, ids["一"])["TITLE"] == ["一"]


def test_export_mp3_compose_omits_intl_frames(client, library, settings):
    open_ws(client)
    aid, _ids = intl_album(client)
    prof = put_profile(client, flac={"intl_titles": "off", "template": STD}, mp3={"template": STD, "intl_titles": "compose"})
    pl = plan(client, ("mp3",), [aid], profile=prof)
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0
    mp3 = ID3(next(settings.export_mp3.rglob("01. 一 (One).mp3")))
    assert str(mp3["TIT2"]) == "一 (One)" and str(mp3["TALB"]) == "夜 (Night)"
    assert [f for f in mp3.getall("TXXX") if "INTL" in f.desc.upper()] == []
    assert all("INTL" not in str(k).upper() for k in mp3)


def test_export_template_variables_orig_and_intl(client, library, settings):
    open_ws(client)
    aid, _ids = intl_album(client)
    tpl = "{artist_orig}/{album_intl|album_orig}/{track:02}. {title_intl|title_orig}"
    prof = put_profile(client, flac={"template": tpl, "intl_titles": "compose"}, mp3={"template": tpl, "intl_titles": "off"})
    pl = plan(client, ("flac", "mp3"), [aid], profile=prof)
    assert pl["ok"], pl
    got = {(i["destination"], i["path"]) for i in pl["items"]}
    # the variables do not depend on the option: {title_intl} empty when absent, {*_orig} always the original
    assert ("flac", "ユキ/Night/01. One.flac") in got and ("mp3", "ユキ/Night/01. One.mp3") in got
    assert ("flac", "ユキ/Night/01. 三.flac") in got  # no international title: falls back through the chain
    assert plan_item_count(pl, "flac") == 4


def plan_item_count(pl: dict, dest: str) -> int:
    return len([i for i in pl["items"] if i["destination"] == dest])


def test_plan_token_follows_the_option_and_the_format(client, library):
    open_ws(client)
    aid, _ids = intl_album(client)
    on = put_profile(client, flac={"template": STD, "intl_titles": "compose"})
    t_on = plan(client, ("flac",), [aid], profile=on)["token"]
    assert plan(client, ("flac",), [aid], profile=on)["token"] == t_on  # stable
    assert client.put("/api/settings/general", json={"intl_format": "{international} - {original}"}).status_code == 200
    plan_fmt = plan(client, ("flac",), [aid], profile=on)
    assert plan_fmt["token"] != t_on
    assert ("flac", "Yuki - ユキ/Night - 夜/01. One - 一.flac") in {(i["destination"], i["path"]) for i in plan_fmt["items"]}
    off = put_profile(client, flac={"template": STD, "intl_titles": "off"})
    assert plan(client, ("flac",), [aid], profile=off)["token"] != plan_fmt["token"]


def test_option_does_nothing_without_intl_tags(client, library, settings):
    open_ws(client)
    aid = album_id(client, "Night")
    prof = put_profile(client, flac={"template": STD, "intl_titles": "compose"})
    pl = plan(client, ("flac",), [aid], profile=prof)
    assert {i["path"] for i in pl["items"] if i["destination"] == "flac"} >= {"Yuki/Night/01. T11.flac"}
    run = run_export(client, pl)
    assert run["totals"]["error"] == 0
    assert flac_of(settings.export_flac, "01. T11.flac")["TITLE"] == ["T11"]


@needs_opus
@needs_aac
def test_compose_omits_intl_tags_from_opus_and_mp4_files(client, library, settings):
    from mutagen.mp4 import MP4
    from mutagen.oggopus import OggOpus

    open_ws(client)
    aid, _ids = intl_album(client)
    for codec, ext in (("opus", "opus"), ("aac", "m4a")):
        prof = put_profile(client, opus={"enabled": True, "codec": codec, "template": STD, "intl_titles": "compose"})
        pl = plan(client, ("opus",), [aid], profile=prof)
        assert pl["ok"], pl
        run = run_export(client, pl, conflict="overwrite")
        assert run["totals"]["error"] == 0
        f = next(settings.export_mp3.rglob(f"01. 一 (One).{ext}"))
        if codec == "opus":
            tags = {k.upper(): v for k, v in OggOpus(f).tags}
            assert tags["TITLE"] == "一 (One)" and not any(k.endswith("_INTL") for k in tags)
        else:
            atoms = MP4(f).tags
            assert atoms["\xa9nam"] == ["一 (One)"]
            assert not any("INTL" in str(k).upper() for k in atoms)


def test_finding_is_wired_and_goes_away_when_every_field_has_an_intl_value(client, library):
    open_ws(client)
    aid = album_id(client, "Night")

    def finding() -> dict[str, Any] | None:
        a = next(a for a in client.get("/api/albums").json(raw=True) if a["id"] == aid)
        return next((f for f in a["findings"] if f["key"] == "intl_titles"), None)

    assert finding() is None  # Latin tags: nothing to look up
    ids = japanese(client, aid)
    f = finding()
    assert f is not None and f["tier"] == "note" and f["dismissible"] and not f["dismissed"]
    assert f["action"]["type"] == "review" and f["action"]["review_kind"] == "intl_titles"
    assert f["action"]["label"]["code"] == "intl.review_label"
    every = sorted(ids.values())
    edits = [{"tag": t, "track_ids": every, "value": v} for t, v in (("ARTIST", "Yuki"), ("ALBUM", "Night"))]
    edits += [{"tag": "TITLE", "track_ids": [i], "value": f"T{n}"} for n, i in enumerate(every)]
    assert client.post(f"/api/albums/{aid}/intl-titles/apply", json={"edits": edits}).status_code == 200
    assert finding() is None  # every CJK field has its international value
    assert client.post("/api/workspace/undo").status_code == 200
    assert finding() is not None
    # Keep original titles = dismiss: still listed, not counted
    assert client.post(f"/api/albums/{aid}/findings/intl_titles/dismiss").status_code == 200
    f = finding()
    assert f is not None and f["dismissed"] is True
    a = next(a for a in client.get("/api/albums").json(raw=True) if a["id"] == aid)
    assert a["tiers"]["note"] == sum(x.get("count", 1) for x in a["findings"] if x["tier"] == "note" and not x["dismissed"])  # occurrences


# ------------------------------------------------------------------ review fixes: titles, editions, no date


def _rel(i: int, country: str, fmt: str, label: str, catno: str, titles: list[str], year: int = 2016) -> dict[str, Any]:
    return {
        "id": i, "title": "しあわせになるから、なろうよ", "year": year, "country": country,
        "artists": [{"name": "JYOCHO (2)", "anv": "JYOCHO"}],
        "formats": [{"name": fmt, "qty": "1"}], "labels": [{"name": label, "catno": catno}],
        "identifiers": [{"type": "Barcode", "value": f"49000{i}"}],
        "tracklist": [{"position": str(n), "title": t, "type_": "track", "duration": ""} for n, t in enumerate(titles, 1)],
    }


JY_TRACKS = ["春の歌", "夜の窓", "終わりの朝"]


def jyocho(editions: dict[int, dict[str, Any]]):
    def route(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "api.discogs.com":
            return None
        if u.path == "/database/search":
            return {"results": [{"id": min(editions), "type": "release", "master_id": 70, "year": 2016, "country": "Japan"}]}
        if u.path == "/masters/70/versions":
            return {"versions": [{"id": i, "country": r["country"]} for i, r in editions.items()]}
        if u.path.startswith("/releases/"):
            return editions.get(int(u.path.rsplit("/", 1)[1]))
        return None

    return route


def jyocho_album(date: str = "") -> tuple[it.AlbumIn, dict[int, T.Tags]]:
    tracks = [it.TrackIn(i, 1, i, None, t) for i, t in enumerate(JY_TRACKS, 1)]
    tags = {t.id: {"ARTIST": ["JYOCHO"], "ALBUMARTIST": ["JYOCHO"], "ALBUM": ["しあわせになるから、なろうよ"], "TITLE": [t.title]}
            for t in tracks}
    return it.AlbumIn("JYOCHO", "JYOCHO", "しあわせになるから、なろうよ", date, tracks), tags


def test_releases_carry_what_tells_two_editions_apart_and_are_sorted(monkeypatch):
    combined = ["春の歌 (Spring Song)", "夜の窓 (Window at Night)", "終わりの朝 (Morning of the End)"]
    eds = {
        7001: _rel(7001, "Japan", "CD", "Toy's Factory", "TFCC-86001", JY_TRACKS),
        7002: _rel(7002, "US", "File", "Bandcamp", "", combined),
        7003: _rel(7003, "Europe", "Vinyl", "Pressing", "PR-1", combined),
    }
    use(monkeypatch, empty_mb, jyocho(eds))
    album, tags = jyocho_album("2016")
    res = go(album, tags, token="T")
    d = [r for r in res["release_candidates"] if r["source"] == "discogs"]
    # Western editions first; the first full one stops the list
    assert d[0]["country"] in ("US", "Europe") and d[0]["id"] in ("discogs:7002", "discogs:7003")
    first = d[0]
    assert first["discogs_id"] in ("7002", "7003") and first["barcode"].startswith("49000")
    assert first["formats"] in ([{"name": "digital", "qty": 1}], [{"name": "vinyl", "qty": 1}])
    assert first["label"] in ("Bandcamp", "Pressing") and first["date_checked"] is True


def test_musicbrainz_release_has_country_format_label_barcode_and_duplicates_collapse(monkeypatch):
    mb_release = {
        "id": "aaaa", "title": "Night", "date": "2020-05-01", "track-count": 4, "country": "JP", "barcode": "4988000000",
        "artist-credit": [{"name": "Yuki"}], "media": [{"format": "CD", "disc-count": 1}, {"format": "Digital Media", "disc-count": 1}],
        "label-info": [{"catalog-number": "ABC-1", "label": {"name": "Some Label"}}],
    }

    def mb(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "musicbrainz.org":
            return None
        if u.path.endswith("/release"):
            return {"releases": [mb_release, dict(mb_release)]}  # the same id twice
        return {"artists": []}

    use(monkeypatch, mb)
    tr = [it.TrackIn(i, 1, i, None, f"曲{i}") for i in range(1, 5)]
    al = it.AlbumIn("Yuki", "Yuki", "Night", "2020-05-01", tr)
    res = go(al, {t.id: {"TITLE": [t.title], "ALBUM": ["Night"], "ARTIST": ["Yuki"]} for t in tr})
    mb_rel = [r for r in res["release_candidates"] if r["source"] == "musicbrainz"]
    assert len(mb_rel) == 1  # same source and id: once
    r = mb_rel[0]
    assert (r["country"], r["label"], r["catno"], r["barcode"]) == ("JP", "Some Label", "ABC-1", "4988000000")
    assert r["formats"] == [{"name": "cd", "qty": 1}, {"name": "digital", "qty": 1}]
    assert r["discogs_id"] is None


def test_chosen_release_drives_the_recommendations_and_reports_what_it_provides(monkeypatch):
    combined = ["春の歌 (Spring Song)", "夜の窓 (Window at Night)", "終わりの朝 (Morning of the End)"]
    eds = {
        7001: _rel(7001, "Japan", "CD", "Toy's Factory", "TFCC-86001", JY_TRACKS),
        7002: _rel(7002, "US", "File", "Bandcamp", "", combined),
    }
    use(monkeypatch, jyocho(eds), mb_jyocho())
    album, tags = jyocho_album("2016")
    auto = go(album, tags, token="T")
    by_id = {r["id"]: r for r in auto["release_candidates"]}
    assert by_id["discogs:7002"]["provides"] == {"album": False, "artist": False, "tracks": 3, "tracks_total": 3}
    assert by_id[f"musicbrainz:{mb_id(88)}"]["provides"]["tracks"] == 3
    assert by_id[f"musicbrainz:{mb_id(88)}"]["provides"]["album"] is True
    assert field(auto, "ALBUM", album.album)["candidates"][0]["source"] == "musicbrainz"
    picked = go(album, tags, token="T", release="discogs:7002")
    assert picked["chosen"] == "discogs:7002"
    t1 = field(picked, "TITLE", "春の歌")
    got = values(t1)
    assert got[0] == ("Spring Song", "discogs", "translation", "full") and t1["candidates"][0]["chosen"] is True
    assert t1["recommended"] == 0
    assert any(s == "musicbrainz" for _, s, _, _ in got)
    alb = field(picked, "ALBUM", album.album)
    assert alb["recommended"] is None and any(s == "musicbrainz" for _, s, _, _ in values(alb))


def mb_jyocho():
    return mb_releases([mb_release(88, "Happy Becoming", [[(i, f"Song {i}") for i in (1, 2, 3)]], date="2016-05-01")])


def test_chosen_release_without_latin_track_titles_recommends_nothing_for_tracks(monkeypatch):
    eds = {7001: _rel(7001, "Japan", "CD", "Toy's Factory", "TFCC-86001", JY_TRACKS)}
    use(monkeypatch, jyocho(eds), mb_jyocho())
    album, tags = jyocho_album("2016")
    res = go(album, tags, token="T", release="discogs:7001")
    rel = next(r for r in res["release_candidates"] if r["id"] == "discogs:7001")
    assert rel["provides"] == {"album": False, "artist": False, "tracks": 0, "tracks_total": 3}
    titles = [f for f in res["fields"] if f["tag"] == "TITLE"]
    assert titles and all(f["recommended"] is None for f in titles)
    assert all(any(c["source"] == "musicbrainz" for c in f["candidates"]) for f in titles)


@pytest.mark.parametrize("value", [
    "回想増えた (New Reminiscences)", "回想増えた [New Reminiscences]", "回想増えた = New Reminiscences",
    "回想増えた / New Reminiscences", "回想 増えた　(New Reminiscences)",
])
def test_combined_titles_are_split(value):
    got = it.split_combined(value, "回想増えた")
    assert got is not None and got[1] == "New Reminiscences" and got[0].replace("　", "").replace(" ", "") == "回想増えた"


def test_combined_titles_same_script_cjk_and_false_positives():
    # the original is the local value in another script (Cyrillic), or CJK that differs in spacing / punctuation
    assert it.split_combined("Привет (Hello)", "Привет") == ("Привет", "Hello")
    assert it.split_combined("君の名は (Your Name.)", "君の名は。") == ("君の名は", "Your Name.")
    assert it.split_combined("全然違う (Something)", "君の名は。") == ("全然違う", "Something")  # CJK original
    # no false positives: version markers, Latin locals, Latin originals that differ, nothing in brackets
    assert it.split_combined("Song (Remix)", "Song") is None
    assert it.split_combined("夢 (Remix)", "夢") is None and it.split_combined("夢 (Instrumental)", "夢") is None
    assert it.split_combined("夢 (Live Ver.)", "夢") is None
    assert it.split_combined("Song (Reprise)", "夢") is None
    assert it.split_combined("Other Song (Name)", "夢") is None
    assert it.split_combined("夢", "夢") is None and it.split_combined("夢 (夢)", "夢") is None
    assert it.split_combined("Foo (Bar)", "Foo") is None  # a Latin local title has nothing to translate


def test_combined_titles_in_a_discogs_tracklist_become_translations(monkeypatch):
    eds = {7001: _rel(7001, "Japan", "CD", "L", "C", ["春の歌 (Spring Song)", "夜の窓 / Window at Night", "終わりの朝 (Remix)"])}
    use(monkeypatch, empty_mb, jyocho(eds))
    album, tags = jyocho_album("2016")
    res = go(album, tags, token="T")
    assert values(field(res, "TITLE", "春の歌")) == [("Spring Song", "discogs", "translation", "full")]
    assert values(field(res, "TITLE", "夜の窓"))[0][0] == "Window at Night"
    assert field(res, "TITLE", "終わりの朝")["candidates"] == []


def test_combined_album_and_artist_titles(monkeypatch):
    ed = _rel(7001, "Japan", "CD", "L", "C", JY_TRACKS)
    ed.update(title="しあわせになるから、なろうよ (Let's Be Happy)", artists=[{"name": "ジョチョ (2)", "anv": "ジョチョ [JYOCHO]"}])
    use(monkeypatch, empty_mb, jyocho({7001: ed}))
    album, tags = jyocho_album("2016")
    res = go(album, tags, token="T")
    assert values(field(res, "ALBUM", album.album)) == [("Let's Be Happy", "discogs", "translation", "full")]


def test_album_without_date_requires_more_than_artist_and_count():
    tr = [it.TrackIn(i, 1, i, None, "t") for i in range(1, 4)]
    nodate = it.AlbumIn("toe", "toe", "For Long Tomorrow", "", tr)
    assert not it.has_date(nodate) and it.has_date(it.AlbumIn("a", "a", "b", "2013", tr))
    assert it.confidence(nodate, "2013-10-16", 3, title="For Long Tomorrow") == "full"
    assert it.confidence(nodate, "2013-10-16", 3, artist="TOE") == "low"
    assert it.confidence(nodate, "2013-10-16", 3, title="Other", artist="Other") == "low"  # tracks only
    assert it.confidence(nodate, "2013-10-16", 4, title="For Long Tomorrow") is None
    # CJK local text: provider ranking alone cannot establish identity
    cjk = it.AlbumIn("ジョチョ", "ジョチョ", "しあわせ", "", tr)
    assert it.confidence(cjk, None, 3, title="Happy", artist="JYOCHO") == "low"
    assert it.confidence(cjk, None, 3, title="Happy", artist="JYOCHO", best_hit=True) == "low"
    # with a DATE nothing changes
    dated = it.AlbumIn("toe", "toe", "For Long Tomorrow", "2013-10-16", tr)
    assert it.confidence(dated, "2013-10-16", 3, title="For Long Tomorrow") == "full" and it.confidence(dated, "2014-01-01", 3, title="For Long Tomorrow") == "low"


def test_no_date_discogs_release_is_full_and_says_the_date_was_not_checked(monkeypatch):
    combined = ["春の歌 (Spring Song)", "夜の窓 (Window at Night)", "終わりの朝 (Morning of the End)"]
    use(monkeypatch, empty_mb, jyocho({7002: _rel(7002, "US", "File", "Bandcamp", "", combined)}))
    album, tags = jyocho_album("")
    res = go(album, tags, token="T")
    rel = next(r for r in res["release_candidates"] if r["source"] == "discogs")
    assert rel["confidence"] == "full" and rel["date_checked"] is False
    t1 = field(res, "TITLE", "春の歌")
    assert t1["recommended"] == 0 and t1["candidates"][0]["value"] == "Spring Song"


@pytest.mark.parametrize("source", ["discogs", "musicbrainz"])
def test_selected_release_with_another_date_can_be_confirmed_by_tracks(monkeypatch, source):
    album, tags = jyocho_album("2018")
    translations = ["Spring Song", "Window at Night", "Morning of the End"]
    for track, duration in zip(album.tracks, [200.0, 130.0, 345.0], strict=True):
        track.duration = duration
    if source == "discogs":
        release = _rel(7001, "US", "CD", "L", "C", translations)
        for track, duration in zip(release["tracklist"], ["3:20", "2:10", "5:45"], strict=True):
            track["duration"] = duration
        use(monkeypatch, empty_mb, jyocho({7001: release}))
    else:
        release = mb_release(88, "Happy Becoming", [list(enumerate(translations, 1))], date="2016-05-01")
        release["artist-credit"] = [{"name": "Jyocho"}]
        for track, duration in zip(release["media"][0]["tracks"], [200000, 130000, 345000], strict=True):
            track["length"] = duration
        use(monkeypatch, mb_releases([release]))
    res = go(album, tags, token="T" if source == "discogs" else "")
    rel = res["release_candidates"][0]
    assert rel["source"] == source and rel["confidence"] == "full"
    assert rel["tracklist_matches"] is True and rel["date_matches"] is False
    title = field(res, "TITLE", JY_TRACKS[0])
    assert title["candidates"][title["recommended"]]["value"] == "Spring Song"


def test_toe_latin_album_with_japanese_tracks_recommends_every_track(monkeypatch):
    titles_jp = ["回想増えた", "昨夜", "去る"]
    titles_en = ["New Reminiscences", "Last Night", "Leave"]
    direct = mb_release(9, "For Long Tomorrow", [list(enumerate(titles_en, 1))], date="2013-10-16")
    for track in direct["media"][0]["tracks"]:
        track["length"] = 300000
    use(monkeypatch, mb_releases([direct]))
    tr = [it.TrackIn(i, 1, i, 300.0, t) for i, t in enumerate(titles_jp, 1)]
    album = it.AlbumIn("toe", "toe", "For Long Tomorrow", "2013-10-16", tr)
    tags = {t.id: {"ARTIST": ["toe"], "ALBUMARTIST": ["toe"], "ALBUM": ["For Long Tomorrow"], "TITLE": [t.title]} for t in tr}
    res = go(album, tags)
    rows = [f for f in res["fields"] if f["tag"] == "TITLE"]
    assert [f["recommended"] for f in rows] == [0, 0, 0] and all(f["existing"] is None for f in rows)
    assert all(f["candidates"][0]["confidence"] == "full" for f in rows)
    assert field(res, "ALBUM", "For Long Tomorrow")["candidates"] == []  # Latin and identical: nothing to offer


def test_artist_alternatives_follow_names():
    from flacflow.core.overlay import TagOp, apply_ops

    tags = {"ARTIST": ["春", "秋"], "ARTIST_INTL": ["Haru", "Aki"]}
    assert apply_ops(tags, [TagOp("set", "ARTIST", ["秋"])])["ARTIST_INTL"] == ["Aki"]
    assert apply_ops(tags, [TagOp("set", "ARTIST", ["秋", "春"])])["ARTIST_INTL"] == ["Aki", "Haru"]
    assert "ARTIST_INTL" not in apply_ops(tags, [TagOp("set", "ARTIST", ["冬"])])


def test_various_does_not_become_a_track_credit():
    from flacflow.i18n import Msg

    album = it.AlbumIn("宇多田ヒカル", "Various Artists", "夜", "2016", [it.TrackIn(1, 1, 1, None, "夢")])
    release = it.Release("discogs", "1", "Night", "Various", "2016", 1, "full", Msg("intl.detail_mb_alias"))
    rows = it.rows_of(album, {1: {"ARTIST": ["宇多田ヒカル"], "ALBUMARTIST": ["Various Artists"]}})
    artist = it.build_fields(rows, it._discogs_cands(album, release, []))[0]
    assert artist["tag"] == "ARTIST" and artist["candidates"] == []


def test_additional_artists_and_regional_aliases(monkeypatch):
    def mb(url):
        if urlsplit(url).path.endswith("/artist") and "秋" in _q(url)["query"]:
            return {"artists": [{"name": "秋", "aliases": [{"name": "Aki", "locale": "en_US"}]}]}
        return empty_mb(url)

    use(monkeypatch, mb)
    tracks = [it.TrackIn(1, 1, 1, 2, "一"), it.TrackIn(2, 1, 2, 3, "二")]
    album = it.AlbumIn("春", "Various Artists", "季節", "", tracks)
    result = go(album, {1: {"ARTIST": ["春"]}, 2: {"ARTIST": ["夏", "秋"]}})
    assert values(field(result, "ARTIST", "秋")) == [("Aki", "musicbrainz", "alias", "full")]
    assert field(result, "ARTIST", "春")["candidates"] == []


def test_musicbrainz_recording_credit_alias_stays_with_its_track(monkeypatch):
    release = mb_release(77, "Season", [[(1, "Spring"), (2, "Autumn")]])
    release["media"][0]["tracks"][1]["recording"]["artist-credit"] = [
        {"artist": {"name": "秋", "aliases": [{"name": "Autumn Singer", "locale": "en-GB"}]}}
    ]
    use(monkeypatch, mb_releases([release]))
    tracks = [it.TrackIn(1, 1, 1, 0.3, "一"), it.TrackIn(2, 1, 2, 0.3, "二")]
    album = it.AlbumIn("春", "Various Artists", "Season", "2020", tracks)
    result = go(album, {1: {"ARTIST": ["春"]}, 2: {"ARTIST": ["秋"]}})
    assert values(field(result, "ARTIST", "秋")) == [("Autumn Singer", "musicbrainz", "alias", "full")]
    assert field(result, "ARTIST", "春")["candidates"] == []


def test_common_normalization_preserves_variants_but_never_invents_credit_links():
    from flacflow.core import artist_credits as credits
    from flacflow.core.overlay import align_alternatives

    credit = credits.Credit("雪  feat.  風", [1], ["Yuki", "Wind"])
    key = credits.layout_key("ARTIST")
    original = {"ARTIST": [credit.original], "ARTIST_INTL": [credit.alternate], key: [credit.serialized()],
                "TITLE": ["曲  一"], "TITLE_INTL": ["Song"]}
    normalized = align_alternatives(original, {**original, "TITLE": ["曲 一"], "ARTIST": ["雪 feat. 風"]})
    assert normalized["TITLE_INTL"] == ["Song"]
    assert normalized["ARTIST_INTL"] == ["Yuki feat. Wind"]
    assert credits.layouts(normalized, "ARTIST")["雪 feat. 風"].international == ["Yuki", "Wind"]
    for names in (["雪", "風"], ["雪 with 風"], ["雪 feat. 風", "雪 feat. 風"]):
        detached = align_alternatives(original, {**original, "ARTIST": names})
        assert "ARTIST_INTL" not in detached and key not in detached
    assert intl_finding([{"ARTIST": ["雪", "風"], "ARTIST_INTL": ["Yuki", "風"]}])
    partial = credits.Credit(credit.original, [1], ["Yuki", ""])
    assert intl_finding([{**original, "ARTIST_INTL": [partial.alternate], key: [partial.serialized()]}])


def test_repeated_credit_variants_and_missing_values_are_separate():
    album, _ = jyocho_album()
    tags = {i: {"ARTIST": ["秋"], "ARTIST_INTL": [v]} for i, v in enumerate(["Aki", "Autumn", "秋"], 1)}
    rows = [r for r in it.rows_of(album, tags) if r["tag"] == "ARTIST"]
    assert [(r["track_ids"], r["existing"]) for r in rows] == [([1], "Aki"), ([2], "Autumn"), ([3], None)]
    tags[1] = {"ARTIST": ["秋", "秋"]}
    assert it.rows_of(album, tags)[0]["ambiguous"] is True


@pytest.mark.parametrize("partial", [False, True])
def test_jyocho_regional_names_are_track_scoped_and_dates_are_separate(monkeypatch, partial):
    from flacflow.i18n import Msg

    jp = ["Lucky Mother", "碧い家", "hills", "tree, stone", "ほんとうのかたち", "三つに分けること", "グラスの底は、夜"]
    us = ["Lucky Mother", "The Bluish House", "Hills", "Tree, Stone", "A True Figure Of",
          "Becoming One-third", "A Glass of Night"]
    durations = [112360, 353893, 298360, 69240, 233360, 258507, 367907]
    tracks = [it.TrackIn(i, 1, i, ms / 1000, name) for i, (name, ms) in enumerate(zip(jp, durations, strict=True), 1)]
    album = it.AlbumIn("JYOCHO", "JYOCHO", "碧い家で僕ら暮らす", "2017", tracks[-1:] if partial else tracks)
    tags = {t.id: {"TITLE": [t.title], "ALBUM": [album.album]} for t in album.tracks}

    def regional(names):
        return [
            it.RemoteTrack(1, t.id, t.duration, names[t.id - 1], store_track_id=str(1273975259 + t.id),
                           store_date="2017-08-30" if t.id == 7 else "2017-09-13")
            for t in tracks
        ]

    rel = it.Release("itunes", "1273975257", "Days in the Bluish House", "JYOCHO", "2017-09-13", 7,
                     "low" if partial else "full", Msg("intl.detail_bare"), info={"store": "US"}, tracklist=regional(us))
    regional_jp = regional(jp)
    if not partial:
        tracks[3].title = "tree,stone"
        tags[4]["TITLE"] = ["tree,stone"]
    monkeypatch.setattr(it.store, "regional_tracks", lambda rid, ua, country: (
        {"collectionId": rid, "collectionName": album.album, "releaseDate": "2017-09-13"}, regional_jp,
    ))
    fields = it.build_fields(it.rows_of(album, tags), it._itunes_cands(album, rel, "test"))
    selected = [r["candidates"][r["recommended"]] for r in fields if r["recommended"] is not None]
    assert [c["value"] for c in selected] == ([us[-1]] if partial else [rel.title, us[1], *us[4:]])
    styles = [(r["track_ids"], c["value"], c["release"]) for r in fields for c in r["candidates"] if c.get("style_only")]
    assert styles == ([] if partial else [([3], "Hills", rel.ref), ([4], "Tree, Stone", rel.ref), ([4], "tree, stone", rel.ref)])
    last = selected[-1]
    assert last["market"] == "US" and last["track_ref"] == "1273975266"
    assert last["track_date"] == "2017-08-30" and last["collection_date"] == "2017-09-13"
    if partial:
        assert all(r["track_ids"] == [7] for r in fields)
        regional_jp[-1].store_track_id = "1234"
        assert not any(c.confidence == "full" for c in it._itunes_cands(album, rel, "test"))


def test_unavailable_release_does_not_preselect_another_market(monkeypatch):
    use(monkeypatch, mb_jyocho())
    album, tags = jyocho_album("2016")
    result = go(album, tags, release="discogs:7001")
    assert result["release_candidates"] and result["chosen"] is None
    assert result["unavailable_release"] == "discogs:7001"
    assert all(not row["candidates"] and row["recommended"] is None for row in result["fields"])


def test_edition_capitalization_is_rendered_once_and_round_trips():
    from flacflow.core.intl_compose import source_names

    tags = {"TITLE": ["pure circle"], "TITLE_INTL": ["Pure Circle"], "ARTIST": ["JYOCHO"], "ARTIST_INTL": ["Jyocho"]}
    for mode in ("intl_keep", "compose_both"):
        out = export_tags(tags, mode, DEFAULT_FORMAT)
        assert out["TITLE"] == ["Pure Circle"] and out["TITLE_ORIGINAL"] == ["pure circle"]
        assert out["ARTIST"] == ["Jyocho"] and out["ARTIST_ORIGINAL"] == ["JYOCHO"]
        restored = source_names(out, mode, DEFAULT_FORMAT)
        assert restored["ARTIST"] == ["JYOCHO"] and restored["ARTIST_INTL"] == ["Jyocho"]
        assert restored["TITLE"] == ["pure circle"] and restored["TITLE_INTL"] == ["Pure Circle"]
    assert export_tags(tags, "off", DEFAULT_FORMAT) == {"TITLE": ["pure circle"], "ARTIST": ["JYOCHO"]}
    assert export_tags(tags, "compose", DEFAULT_FORMAT)["TITLE"] == ["Pure Circle"]


def test_latin_edition_style_is_opt_in_for_all_four_tags(monkeypatch):
    from flacflow.core.export.artist_tags import destination_tags
    from flacflow.core.export.profiles import FlacConfig

    originals = ["RiverSong", "Concentration", "AM2:00", "Utakata"]
    remote = ["River Song", "Concentration", "AM 2:00", "Utakata"]
    tracks = [it.TrackIn(i, 1, i, 180 + i, title) for i, title in enumerate(originals, 1)]
    album = it.AlbumIn("DaijiroNakagawa", "DaijiroNakagawa", "LoopLullaby", "2022", tracks)
    tags = {t.id: {"TITLE": [t.title], "ALBUM": [album.album], "ARTIST": [album.artist],
                   "ALBUMARTIST": [album.albumartist]} for t in tracks}
    rel = it.Release("itunes", "1611713036", "Loop Lullaby", "Daijiro Nakagawa", "2022", 4,
                     "full", it.Msg("intl.detail_bare"), info={"store": "US"},
                     tracklist=[it.RemoteTrack(1, t.id, t.duration, remote[t.id - 1]) for t in tracks])

    def find(*args, **kwargs):
        kwargs["on_source"]("itunes", [rel], rel)
        return it.ident.IdentityResult(rel, [rel], {"itunes": rel}, [])

    monkeypatch.setattr(it, "find_release", find)
    monkeypatch.setattr(it, "_mb_artist_cands", lambda *args: [])
    result = it.search(album, tags, "test", release=rel.ref, itunes=True)
    assert all(f["recommended"] is None for f in result["fields"])
    assert [(f["tag"], c["value"]) for f in result["fields"] for c in f["candidates"] if c.get("edition_style")] == [
        ("ARTIST", rel.artist), ("ALBUMARTIST", rel.artist), ("ALBUM", rel.title),
        ("TITLE", "River Song"), ("TITLE", "AM 2:00"),
    ]
    assert {c["tag"] for c in result["artist_credits"] if c["suggestions"][album.artist][0]["edition_style"]} == {
        "ARTIST", "ALBUMARTIST",
    }
    source = {"TITLE": ["tree,stone"], "TITLE_INTL": ["Tree, Stone"], "ALBUM": ["LoopLullaby"],
              "ALBUM_INTL": ["Loop Lullaby"], "ARTIST": ["JYOCHO"], "ARTISTS": ["JYOCHO"],
              "ARTIST_INTL": ["Jyocho"], "ALBUMARTIST": ["DaijiroNakagawa"], "ALBUMARTIST_INTL": [rel.artist]}
    for mode in ("compose_both", "intl_both"):
        out = destination_tags(source, FlacConfig(intl_titles=mode), DEFAULT_FORMAT)
        for tag in T.INTL_BASES:
            assert out[tag] == source[tag + "_INTL"]
            assert out[tag + "_ORIGINAL"] == source[tag]
        assert out["ARTISTS"] == ["Jyocho"]


@pytest.mark.parametrize(("original", "alternate", "allowed"), [
    ("tree,stone", "Tree, Stone", True), ("RiverSong", "River Song", True), ("AM2:00", "AM 2:00", True),
    ("Don't", "Don’t", True), ("Café", "Café", False), ("Cafe", "Café", False),
    ("RiverSong", "River Song (Live)", False), ("RiverSong", "River Song (Remastered)", False),
    ("AC/DC", "ACDC", False), ("RiverSong", "River Song!", False), ("A+B", "AB", False),
])
def test_editorial_spelling_preserves_punctuation_and_versions(original, alternate, allowed):
    from flacflow.core.intl_style import editorial_variant

    assert editorial_variant(original, alternate) is allowed


@pytest.mark.parametrize("suffix", ["Live", "Remastered"])
def test_edition_spelling_never_transfers_a_different_version(suffix):
    track = it.TrackIn(1, 1, 1, 220, "RiverSong")
    album = it.AlbumIn("Daijiro Nakagawa", "Daijiro Nakagawa", "Loop Lullaby", "2022", [track])
    remote = it.RemoteTrack(1, 1, 220, f"River Song ({suffix})")
    assert it._title_pairs(album, [remote]) == {}


@pytest.mark.parametrize("duration", ["", "3:00", "3:10"])
def test_selected_discogs_edition_preserves_spacing_variant(monkeypatch, duration):
    album = it.AlbumIn("宇宙コンビニ", "宇宙コンビニ", "月の反射でみてた", "2014", [
        it.TrackIn(1, 1, 1, 90, "Intro"), it.TrackIn(2, 1, 2, 180, "EverythingChanges"),
    ])
    tags = {t.id: {"TITLE": [t.title], "ALBUM": [album.album], "ARTIST": [album.artist]} for t in album.tracks}

    def release(url):
        assert urlsplit(url).path == "/releases/38754273"
        return {"id": 38754273, "title": album.album, "artists": [{"name": album.artist}], "year": 2026,
                "tracklist": [{"position": "1", "title": "Intro", "duration": "1:30"},
                              {"position": "2", "title": "Everything Changes", "duration": duration}]}

    use(monkeypatch, release)
    result = it.search(album, tags, "test", token="test", release="discogs:38754273", selected_only=True)
    row = field(result, "TITLE", "EverythingChanges")
    [candidate] = row["candidates"]
    assert candidate["edition_style"] and candidate["style_only"]
    assert candidate["value"] == "Everything Changes" and candidate["release"] == "discogs:38754273"
    assert candidate["kind"] == "translation" and row["recommended"] is None
    assert (candidate.get("note", {}).get("code") == "intl.note_duration") == (duration == "3:10")


def test_multitrack_and_albumartist_aliases_match_when_corroborated(monkeypatch):
    release = mb_release(88, "六花", [[(1, "エンドロール"), (2, "リプレイ")]])
    artist = {"id": "11111111-1111-1111-1111-111111111111", "name": "ロクデナシ",
              "aliases": [{"name": "Rokudenashi", "locale": "en", "primary": True}]}
    release["artist-credit"] = [{"name": "ロクデナシ", "artist": artist}]
    for track in release["media"][0]["tracks"]:
        track["recording"]["artist-credit"] = [{"name": "ロクデナシ", "artist": artist}]
    use(monkeypatch, mb_releases([release]))
    tracks = [it.TrackIn(1, 1, 1, 0.3, "エンドロール"), it.TrackIn(2, 1, 2, 0.3, "リプレイ")]
    album = it.AlbumIn("ロクデナシ", "ロクデナシ", "六花", "2025", tracks)
    tags = {t.id: {"ARTIST": ["ロクデナシ"], "ALBUMARTIST": ["ロクデナシ"], "ALBUM": ["六花"], "TITLE": [t.title]}
            for t in tracks}
    result = it.search(album, tags, "test", release=f"musicbrainz:{release['id']}", selected_only=True)
    by_tag = {c["tag"]: c.get("suggestions", {}) for c in result["artist_credits"]}
    assert [c["value"] for c in by_tag["ARTIST"]["ロクデナシ"]] == ["Rokudenashi"]
    assert [c["value"] for c in by_tag["ALBUMARTIST"]["ロクデナシ"]] == ["Rokudenashi"]

