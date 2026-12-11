"""International titles (DESIGN 18.10): detection, lookup engine, apply, pipeline, whitelist, export composition.

No real network: ``intl_titles._open`` is replaced by a router over ``data/intl_real.json``, answers captured from the
real iTunes and MusicBrainz services for the owner's examples (RADWIMPS 君の名は。, 十明 変身のレシピ, 宇宙コンビニ
染まる音を確認したら). Discogs needs a token, so its answers are written by hand in the shape of its documented API.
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
from flacflow.core.intl_compose import compose_tags, validate_format
from flacflow.core.online import http as oh
from flacflow.core.rules.base import AlbumContext, TrackState
from flacflow.core.scripts import has_cjk, intl_finding, is_latin_script
from flacflow.core.template import TemplateContext
from flacflow.db.models import Rule

REAL: dict[str, Any] = json.loads((Path(__file__).parent / "data" / "intl_real.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ a fake network


class Net:
    """Replacement of ``intl_titles._open``: routes by host, records every request."""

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


ITUNES_SEARCH = {
    "RADWIMPS": "rad_search", "十明": "toaka_search", "Toaka": "toaka_search",
    "宇宙コンビニ": "uchu_search", "Uchu Conbini": "uchu_search",
}
ITUNES_ARTISTS = {91160335: "rad", 1574639083: "toaka", 724331290: "uchu"}
ITUNES_SONGS = {
    (1434005560, "us"): "rad_songs_us", (1440719364, "jp"): "rad_songs_jp",
    (1781882697, "us"): "toaka_songs_us", (1781882697, "jp"): "toaka_songs_jp",
    (724330814, "us"): "uchu_songs_us", (724330814, "jp"): "uchu_songs_jp",
}
MB_ARTISTS = {"十明": "mb_toaka", "宇宙コンビニ": "mb_uchu", "RADWIMPS": "mb_rad"}


def itunes(url: str) -> Any:
    u = urlsplit(url)
    if u.netloc != "itunes.apple.com":
        return None
    q = _q(url)
    if u.path == "/search":
        return REAL.get(ITUNES_SEARCH.get(q["term"], ""), {"resultCount": 0, "results": []})
    aid, country = int(q["id"]), q.get("country", "us")
    if q["entity"] == "album":
        return REAL[f"{ITUNES_ARTISTS[aid]}_cat_{country}"]
    key = ITUNES_SONGS.get((aid, country))
    return REAL[key] if key else {"resultCount": 0, "results": []}


def musicbrainz(url: str) -> Any:
    u = urlsplit(url)
    if u.netloc != "musicbrainz.org":
        return None
    q = _q(url)
    if u.path.endswith("/artist"):
        name = q["query"].split('"')[1]
        return REAL[MB_ARTISTS[name]] if name in MB_ARTISTS else {"artists": []}
    if u.path.endswith("/release"):
        return REAL["mb_rad_release"] if "君の名は。" in q["query"] else {"releases": []}
    if u.path.endswith("/release/db4ef117-ba81-435a-b1a6-e395998c10b8"):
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
    """A local album shaped after an iTunes tracklist (the Japanese store lists the original titles)."""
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
    net = use(monkeypatch, itunes)
    intl_finding([{"TITLE": ["夢灯籠"]}])
    assert net.calls == []  # detection is offline


# ------------------------------------------------------------------ matching rules


def test_date_and_confidence_rules():
    assert it.date_matches("2016-08-24", "2016-08-24T07:00:00Z") and it.date_matches("2016-08-24", "2016-08-23")
    assert not it.date_matches("2016-08-24", "2016-08-26") and not it.date_matches("2016-08-24", "")
    assert it.date_matches("2016", "2016-12-27") and not it.date_matches("2016", "2017-01-01")
    al = it.AlbumIn("a", "a", "b", "2016-08-24", [it.TrackIn(i, 1, i, None, "t") for i in range(1, 4)])
    assert it.confidence(al, "2016-08-24T07:00:00Z", 3) == "full"
    assert it.confidence(al, "2016-08-24", 9) == "low" and it.confidence(al, "2020-01-01", 3) == "low"
    assert it.confidence(al, "2020-01-01", 9) is None and it.confidence(al, None, None) is None
    yearly = it.AlbumIn("a", "a", "b", "2016", al.tracks)
    assert it.confidence(yearly, "2016-12-31", 3) == "full"  # only a year known: the year decides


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


def test_radwimps_itunes_full_match_with_tracks_and_musicbrainz_aliases(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    res = go(album, tags)
    assert res["errors"] == [] and res["sources"] == {"discogs": "not_configured"}
    refs = [r["id"] for r in res["release_candidates"]]
    assert refs[:2] == ["itunes:1434005560", "itunes:1440719364"]  # the 2017 deluxe (26 tracks) is no candidate
    assert "itunes:1523037769" not in refs and len(refs) == len(set(refs))
    assert res["chosen"] == "itunes:1434005560"
    first = res["release_candidates"][0]
    assert first["confidence"] == "full" and first["tracks"] == 27 and first["title"] == "Your Name."
    assert first["detail"]["code"] == "intl.detail" and first["detail"]["params"]["where"] == "iTunes US"
    assert first["detail"]["params"]["year"] == "2016" and first["detail"]["params"]["n"] == 27
    mb = [r for r in res["release_candidates"] if r["source"] == "musicbrainz"]
    assert {r["confidence"] for r in mb} == {"full", "low"}  # 2016-12-27 and 2017-02-22 editions: track count only
    album_row = field(res, "ALBUM", "君の名は。")
    assert values(album_row) == [
        ("Your Name.", "itunes", "official", "full"),
        ("Kimi no Na wa.", "musicbrainz", "alias", "full"),
        ("Your Name", "musicbrainz", "alias", "full"),
    ]
    assert album_row["recommended"] == 0
    t1 = field(res, "TITLE", "夢灯籠")
    assert values(t1) == [
        ("Dream Lantern", "itunes", "official", "full"),
        ("Yumetourou", "musicbrainz", "alias", "full"),
    ]
    assert t1["recommended"] == 0 and t1["track_ids"] == [1] and t1["intl_tag"] == "TITLE_INTL"
    assert len([f for f in res["fields"] if f["tag"] == "TITLE"]) == 27  # one row per track
    assert field(res, "ARTIST", "RADWIMPS")["candidates"] == []  # already Latin and identical
    assert field(res, "ALBUMARTIST", "RADWIMPS")["recommended"] is None
    # politeness: User-Agent without personal data, MusicBrainz questions only the needed number of times
    assert all(h["User-Agent"] == "FlacFlow/9.9.9 ( https://github.com/gianlucameloni/flacflow )" for h in net.headers)
    assert not net.hosts("api.discogs.com")


def test_radwimps_itunes_urls_and_stores(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    go(album, tags)
    cats = [_q(c) for c in net.hosts("itunes.apple.com") if "/lookup" in c and _q(c)["entity"] == "album"]
    assert [(c["country"], c.get("lang")) for c in cats] == [("us", None), ("jp", "en_us")]
    assert all(c["limit"] == "200" and c["id"] == "91160335" for c in cats)
    search = [_q(c) for c in net.hosts("itunes.apple.com") if "/search" in c]
    assert search[0]["entity"] == "musicArtist" and search[0]["term"] == "RADWIMPS"


def test_toaka_album_from_the_catalogue_without_translated_tracks(monkeypatch):
    use(monkeypatch, itunes, musicbrainz)
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    res = go(album, tags)
    assert res["errors"] == [] and res["chosen"] == "itunes:1781882697"
    # the iTunes artist is found by the MusicBrainz English alias "Toaka" (the Japanese name finds it too, as 1st hit)
    alb = field(res, "ALBUM", "変身のレシピ")
    assert values(alb)[0] == ("Recipe of revolution", "itunes", "official", "full") and alb["recommended"] == 0
    artist = field(res, "ARTIST", "十明")
    got = values(artist)
    assert got[0] == ("Toaka", "itunes", "official", "full")
    assert ("Toaka", "musicbrainz", "alias", "full") in got and ("Toaka", "musicbrainz", "transliteration", "full") in got
    assert {v for v, s, _, _ in got if s == "musicbrainz"} == {"Toaka"}  # "Jumei" (no locale), "Toaka Desu" (ja): ignored
    assert artist["recommended"] == 0
    # the US store lists the album without tracks: the titles come from the JP store, which has none in Latin
    titles = [f for f in res["fields"] if f["tag"] == "TITLE" and has_cjk(f["current"])]
    assert titles and all(f["candidates"] == [] and f["recommended"] is None for f in titles)


def test_toaka_musicbrainz_alias_is_recommended_when_itunes_is_down(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    net.fail["itunes.apple.com"] = urllib.error.HTTPError("u", 500, "boom", {}, None)  # type: ignore[arg-type]
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    res = go(album, tags)
    assert [e["source"] for e in res["errors"]] == ["itunes"] and res["errors"][0]["error"]["code"] == "cover_search.http"
    artist = field(res, "ARTIST", "十明")
    assert values(artist)[0] == ("Toaka", "musicbrainz", "alias", "full") and artist["recommended"] == 0
    assert res["chosen"] is None or res["chosen"].startswith("musicbrainz:")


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
    net = use(monkeypatch, itunes, musicbrainz, discogs)
    album, tags = album_from("uchu_songs_jp", "宇宙コンビニ", "染まる音を確認したら", "2013-10-30")
    res = go(album, tags, token="SECRET")
    assert res["errors"] == [] and res["sources"] == {"discogs": "ok"}
    assert {r["source"] for r in res["release_candidates"]} == {"itunes", "discogs"}
    d = next(r for r in res["release_candidates"] if r["source"] == "discogs")
    assert d["id"] == "discogs:5002" and d["title"] == "Feel the Dyeing Note" and d["confidence"] == "full"
    assert d["tracks"] == 7  # the "heading" row is no track
    assert all(h.get("Authorization") == "Discogs token=SECRET" for c, h in zip(net.calls, net.headers, strict=False) if "discogs" in c)
    assert not any("Authorization" in h for c, h in zip(net.calls, net.headers, strict=False) if "discogs" not in c)  # token goes to Discogs only
    alb = field(res, "ALBUM", "染まる音を確認したら")
    assert values(alb) == [("Feel the Dyeing Note", "itunes", "official", "full"),
                           ("Feel the Dyeing Note", "discogs", "translation", "full")]
    artist = field(res, "ARTIST", "宇宙コンビニ")
    got = values(artist)
    assert got[0] == ("Uchu Conbini", "itunes", "official", "full") and artist["recommended"] == 0
    assert ("Uchū Konbini", "musicbrainz", "transliteration", "full") in got
    assert got.index(("Uchū Konbini", "musicbrainz", "transliteration", "full")) == len(got) - 1  # the last choice
    # the tracks only the Japanese store has in Japanese: English from iTunes, and Discogs for the same recording
    t = field(res, "TITLE", "裁判にかけられた男")
    assert values(t)[0] == ("A Man in a Court", "itunes", "official", "full") and t["recommended"] == 0
    assert (n := [c for c in t["candidates"] if c["source"] == "discogs"])[0]["value"] == "A Man in a Court"
    assert n[0]["confidence"] == "low" and n[0]["kind"] == "translation"
    assert n[0]["note"]["code"] == "intl.note_version"  # "(English Version)" stripped and flagged
    w = field(res, "TITLE", "体温")
    assert [v[0] for v in values(w)] == ["Tenderness", "Warmth"]


def test_discogs_version_qualifier_is_never_recommended(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz, discogs)
    net.fail["itunes.apple.com"] = urllib.error.URLError("down")
    album, tags = album_from("uchu_songs_jp", "宇宙コンビニ", "染まる音を確認したら", "2013-10-30")
    res = go(album, tags, token="SECRET")
    assert [e["source"] for e in res["errors"]] == ["itunes"]
    t = field(res, "TITLE", "裁判にかけられた男")
    assert values(t) == [("A Man in a Court", "discogs", "translation", "low")] and t["recommended"] is None
    assert t["candidates"][0]["note"]["code"] == "intl.note_version"
    assert field(res, "TITLE", "体温")["recommended"] == 0  # "Warmth": full


def test_discogs_not_configured_makes_no_discogs_call(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz, discogs)
    album, tags = album_from("uchu_songs_jp", "宇宙コンビニ", "染まる音を確認したら", "2013-10-30")
    res = go(album, tags, token="")
    assert res["sources"]["discogs"] == "not_configured" and not net.hosts("api.discogs.com")
    assert all(r["source"] != "discogs" for r in res["release_candidates"])


def test_low_confidence_is_listed_but_never_recommended(monkeypatch):
    use(monkeypatch, itunes, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    album.date = "2016-08-24"
    album.tracks = album.tracks[:5]  # 5 tracks: no release has that count, the date alone matches
    res = go(album, tags)
    assert res["release_candidates"] and all(r["confidence"] == "low" for r in res["release_candidates"] if r["source"] == "itunes")
    for f in res["fields"]:
        assert f["recommended"] is None or f["candidates"][f["recommended"]]["confidence"] == "full"
    t1 = field(res, "TITLE", "夢灯籠")
    assert t1["candidates"] and t1["candidates"][0]["confidence"] == "low" and t1["recommended"] is None


def test_release_param_switches_the_matched_release(monkeypatch):
    use(monkeypatch, itunes, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    res = go(album, tags, release="itunes:1440719364")
    assert res["chosen"] == "itunes:1440719364"
    assert field(res, "ALBUM", "君の名は。")["candidates"][0]["detail"]["params"]["where"] == "iTunes JP"


# ------------------------------------------------------------------ recommendation order


def C(source: str, kind: str, conf: str, value: str = "x") -> it.Cand:
    return it.Cand("ALBUM", value, source, kind, conf, {"code": "d", "params": {}})  # type: ignore[arg-type]


def test_recommendation_follows_the_source_order():
    cands = it.order([
        C("musicbrainz", "transliteration", "full", "d"), C("musicbrainz", "alias", "full", "c"),
        C("discogs", "translation", "full", "b"), C("itunes", "official", "full", "a"),
    ])
    assert [c.value for c in cands] == ["a", "b", "c", "d"] and it.recommend(cands) == 0
    # the first FULL candidate in that order, not the first one
    low_first = it.order([C("itunes", "official", "low", "a"), C("discogs", "translation", "full", "b")])
    assert it.recommend(low_first) == 1
    assert it.recommend(it.order([C("itunes", "official", "low")])) is None and it.recommend([]) is None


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
    net = use(monkeypatch, itunes, musicbrainz)
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    go(album, tags)
    n = len(net.calls)
    go(album, tags)
    assert len(net.calls) == n  # every query answered from the in-process cache
    it.clear_cache()
    net2 = use(monkeypatch, itunes, musicbrainz)
    net2.fail["itunes.apple.com"] = [urllib.error.URLError("flaky")]  # fails once, then works
    first = go(album, tags)
    assert [e["source"] for e in first["errors"]] == ["itunes"]
    second = go(album, tags)
    assert second["errors"] == [] and second["chosen"] == "itunes:1781882697"  # the error was not cached


def test_musicbrainz_busy_is_retried_and_throttled(monkeypatch):
    sleeps: list[float] = []
    gate: list[int] = []
    monkeypatch.setattr(oh, "_sleep", sleeps.append)
    monkeypatch.setattr(cs_, "_throttle_musicbrainz", lambda: gate.append(1))
    net = use(monkeypatch, itunes, musicbrainz)
    busy = urllib.error.HTTPError("u", 503, "busy", {}, None)  # type: ignore[arg-type]
    net.fail["musicbrainz.org"] = [busy, busy]
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    res = go(album, tags)
    assert res["errors"] == []
    assert len(sleeps) == 2  # waited before each retry
    assert len(gate) == len(net.hosts("musicbrainz.org"))  # one throttle slot per MusicBrainz request, retries included
    assert values(field(res, "ARTIST", "十明"))[1][1] == "musicbrainz"


def test_musicbrainz_gives_up_after_three_busy_answers(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    busy = urllib.error.HTTPError("u", 503, "busy", {}, None)  # type: ignore[arg-type]
    net.fail["musicbrainz.org"] = [busy] * 50
    album, tags = album_from("toaka_songs_jp", "十明", "変身のレシピ", "2024-12-11")
    res = go(album, tags)
    assert [e["source"] for e in res["errors"]] == ["musicbrainz"]  # reported once, the other sources still answered
    assert res["errors"][0]["error"]["params"]["code"] == 503 and res["chosen"] == "itunes:1781882697"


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
    assert out["ARTIST"] == ["宇宙コンビニ (Uchu Conbini)", "Same"]  # casefold-equal: left alone, value by value
    assert out["TITLE"] == ["体温 (Tenderness)"] and out["ALBUM"] == ["A"] and "ALBUMARTIST" not in out
    assert out["TITLE_INTL"] == ["Tenderness"] and out["TRACKNUMBER"] == ["1"]
    assert compose_tags(tags, "off") == tags and compose_tags(tags, "off") is not tags
    assert compose_tags(tags, "compose", "{international} - {original}")["TITLE"] == ["Tenderness - 体温"]
    assert compose_tags({"TITLE": ["a"]}, "compose") == {"TITLE": ["a"]}  # nothing international: nothing changes
    assert T.writable(tags).keys() == {"ARTIST", "TITLE", "ALBUM", "TRACKNUMBER"}  # *_INTL are never written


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


def tiny_itunes(date: str = "2020-05-01T07:00:00Z", count: int = 4, titles: tuple[str, ...] = ("One", "Two", "Three", "Four")):
    songs = {"resultCount": 5, "results": [{"wrapperType": "collection", "collectionId": 77, "collectionName": "Night"}] + [
        {"wrapperType": "track", "discNumber": 1 if i < 2 else 2, "trackNumber": i % 2 + 1, "trackName": n,
         "trackTimeMillis": 300, "artistName": "Yuki"} for i, n in enumerate(titles)]}

    def route(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "itunes.apple.com":
            return None
        q = _q(url)
        if u.path == "/search":
            return {"results": [{"wrapperType": "artist", "artistId": 5, "artistName": "ユキ"}]}
        if q["entity"] == "album":
            return {"results": [{"wrapperType": "artist", "artistId": 5}, {
                "wrapperType": "collection", "collectionId": 77, "artistName": "Yuki", "collectionName": "Night",
                "releaseDate": date, "trackCount": count}]}
        return songs

    return route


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
    net = use(monkeypatch, tiny_itunes(), empty_mb)
    assert net.calls == []  # opening the workspace and editing never touch the network
    r = client.get(f"/api/albums/{aid}/intl-titles")
    assert r.status_code == 200, r.text
    body = r.json(raw=True)
    assert set(body) == {"release_candidates", "chosen", "fields", "errors", "sources"}
    assert body["sources"] == {"discogs": "not_configured"} and body["errors"] == []
    assert body["chosen"] == "itunes:77"
    rel = body["release_candidates"][0]
    assert set(rel) == {
        "source", "id", "title", "artist", "date", "tracks", "confidence", "detail", "country", "formats", "label",
        "catno", "barcode", "store", "discogs_id", "provides", "date_checked",
    }
    assert rel["confidence"] == "full" and rel["store"] == "US" and rel["formats"] == [{"name": "digital", "qty": 1}]
    assert rel["date_checked"] is True
    rows = body["fields"]
    assert [f["tag"] for f in rows] == ["ARTIST", "ALBUM", "TITLE", "TITLE", "TITLE", "TITLE"]  # ALBUMARTIST: none tagged
    title = next(f for f in rows if f["current"] == "三")
    assert title["track_ids"] == [ids["三"]] and title["candidates"][0]["value"] == "Three" and title["recommended"] == 0
    assert set(title["candidates"][0]) == {"value", "source", "kind", "confidence", "detail"}
    artist = rows[0]
    assert artist["track_ids"] == sorted(ids.values()) and artist["candidates"][0]["value"] == "Yuki"
    assert it_calls(net) > 0
    # ?release= and ?q= are passed on
    r2 = client.get(f"/api/albums/{aid}/intl-titles", params={"q": "Yuki", "release": "itunes:77"})
    assert r2.status_code == 200 and r2.json(raw=True)["chosen"] == "itunes:77"
    assert client.get("/api/albums/99999/intl-titles").status_code == 404


def it_calls(net: Net) -> int:
    return len(net.hosts("itunes.apple.com"))


def test_api_lookup_asks_discogs_only_with_a_token(client, library, monkeypatch):
    open_ws(client)
    aid = album_id(client, "Night")
    japanese(client, aid)
    net = use(monkeypatch, tiny_itunes(), empty_mb, lambda url: {"results": []} if "discogs" in url else None)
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
        {"tag": "ARTIST", "track_ids": sorted(ids.values()), "value": "Yuki", "source": "itunes"},
        {"tag": "album", "track_ids": sorted(ids.values()), "value": "Night", "source": "itunes"},
        {"tag": "TITLE_INTL", "track_ids": [ids["一"]], "value": "One", "source": "musicbrainz"},
        {"tag": "TITLE", "track_ids": [ids["二"]], "value": "Two"},
    ]}
    r = client.post(f"/api/albums/{aid}/intl-titles/apply", json=body)
    assert r.status_code == 200, r.text
    label = r.json(raw=True)["changeset"]["label"]
    label_text = r.json()["changeset"]["label"]
    assert label_text == "Titoli internazionali da iTunes, MusicBrainz (10 tag)"
    assert (label["code"], label["params"]) == ("cs.intl_titles", {"source": "iTunes, MusicBrainz", "n": 10})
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


def test_messages_exist_in_both_languages():
    from flacflow.i18n import CATALOGS, Msg, render

    codes = ["intl.finding", "intl.review_label", "intl.format_invalid", "intl.token_invalid", "intl.export_running",
             "intl.tag_invalid", "intl.track_not_in_album", "intl.note_version", "intl.source_manual", "intl.detail",
             "intl.detail_no_year", "intl.detail_bare", "intl.detail_mb_alias", "intl.detail_mb_sort", "cs.intl_titles"]
    for c in codes:
        assert c in CATALOGS["it"] and c in CATALOGS["en"], c
    m = Msg("cs.intl_titles", source="iTunes", n=1)
    assert "1 tag" in render(m, "en") and "(1 tag)" in render(m, "it")
    assert render(Msg("intl.detail", where="iTunes US", year="2016", n=27), "en") == "iTunes US · 2016 · 27 tracks"
    assert render(Msg("intl.detail", where="iTunes US", year="2016", n=27), "it") == "iTunes US · 2016 · 27 tracce"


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
        assert "tok123" not in doc and "discogs" not in doc.lower()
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


def test_export_composes_per_destination_and_never_writes_intl_tags(client, library, settings):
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


def test_export_mp3_composed_and_intl_never_a_txxx_frame(client, library, settings):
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
def test_intl_tags_are_not_in_opus_or_mp4_files(client, library, settings):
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
    assert r["store"] is None and r["discogs_id"] is None


def test_itunes_release_names_its_store(monkeypatch):
    use(monkeypatch, itunes, musicbrainz)
    album, tags = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    res = go(album, tags)
    first, second = res["release_candidates"][:2]
    assert (first["store"], second["store"]) == ("US", "JP")
    assert first["formats"] == [{"name": "digital", "qty": 1}]


def test_chosen_release_drives_the_recommendations_and_reports_what_it_provides(monkeypatch):
    combined = ["春の歌 (Spring Song)", "夜の窓 (Window at Night)", "終わりの朝 (Morning of the End)"]
    eds = {
        7001: _rel(7001, "Japan", "CD", "Toy's Factory", "TFCC-86001", JY_TRACKS),
        7002: _rel(7002, "US", "File", "Bandcamp", "", combined),
    }
    use(monkeypatch, empty_mb, jyocho(eds), tiny_itunes_jy())
    album, tags = jyocho_album("2016")
    auto = go(album, tags, token="T")
    by_id = {r["id"]: r for r in auto["release_candidates"]}
    assert by_id["discogs:7002"]["provides"] == {"album": False, "artist": False, "tracks": 3, "tracks_total": 3}
    assert by_id["itunes:88"]["provides"]["tracks"] == 3 and by_id["itunes:88"]["provides"]["album"] is True
    # automatic: iTunes first
    assert field(auto, "ALBUM", album.album)["candidates"][0]["source"] == "itunes"
    picked = go(album, tags, token="T", release="discogs:7002")
    assert picked["chosen"] == "discogs:7002"
    t1 = field(picked, "TITLE", "春の歌")
    got = values(t1)
    assert got[0] == ("Spring Song", "discogs", "translation", "full") and t1["candidates"][0]["chosen"] is True
    assert t1["recommended"] == 0
    assert any(s == "itunes" for _, s, _, _ in got)  # the other sources stay as other names
    # the album: the Discogs release has no Latin album title, iTunes does -> available, but not recommended
    alb = field(picked, "ALBUM", album.album)
    assert alb["recommended"] is None and any(s == "itunes" for _, s, _, _ in values(alb))


def tiny_itunes_jy():
    def route(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "itunes.apple.com":
            return None
        q = _q(url)
        if u.path == "/search":
            return {"results": [{"wrapperType": "artist", "artistId": 6, "artistName": "JYOCHO"}]}
        if q["entity"] == "album":
            return {"results": [{"wrapperType": "artist", "artistId": 6}, {
                "wrapperType": "collection", "collectionId": 88, "artistName": "JYOCHO", "collectionName": "Happy Becoming",
                "releaseDate": "2016-05-01T07:00:00Z", "trackCount": 3}]}
        return {"results": [{"wrapperType": "collection", "collectionId": 88}] + [
            {"wrapperType": "track", "discNumber": 1, "trackNumber": n, "trackName": f"Song {n}", "trackTimeMillis": 1000,
             "artistName": "JYOCHO"} for n in (1, 2, 3)]}

    return route


def test_chosen_release_without_latin_track_titles_recommends_nothing_for_tracks(monkeypatch):
    eds = {7001: _rel(7001, "Japan", "CD", "Toy's Factory", "TFCC-86001", JY_TRACKS)}
    use(monkeypatch, empty_mb, jyocho(eds), tiny_itunes_jy())
    album, tags = jyocho_album("2016")
    res = go(album, tags, token="T", release="discogs:7001")
    rel = next(r for r in res["release_candidates"] if r["id"] == "discogs:7001")
    assert rel["provides"] == {"album": False, "artist": False, "tracks": 0, "tracks_total": 3}
    titles = [f for f in res["fields"] if f["tag"] == "TITLE"]
    assert titles and all(f["recommended"] is None for f in titles)  # iTunes titles are offered, not recommended
    assert all(any(c["source"] == "itunes" for c in f["candidates"]) for f in titles)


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


def test_album_without_date_is_full_when_tracks_and_title_or_artist_match():
    tr = [it.TrackIn(i, 1, i, None, "t") for i in range(1, 4)]
    nodate = it.AlbumIn("toe", "toe", "For Long Tomorrow", "", tr)
    assert not it.has_date(nodate) and it.has_date(it.AlbumIn("a", "a", "b", "2013", tr))
    assert it.confidence(nodate, "2013-10-16", 3, title="For Long Tomorrow") == "full"
    assert it.confidence(nodate, "2013-10-16", 3, artist="TOE") == "full"
    assert it.confidence(nodate, "2013-10-16", 3, title="Other", artist="Other") == "low"  # tracks only
    assert it.confidence(nodate, "2013-10-16", 4, title="For Long Tomorrow") is None
    # CJK local text: a Latin title never equals it, the source's best hit does
    cjk = it.AlbumIn("ジョチョ", "ジョチョ", "しあわせ", "", tr)
    assert it.confidence(cjk, None, 3, title="Happy", artist="JYOCHO") == "low"
    assert it.confidence(cjk, None, 3, title="Happy", artist="JYOCHO", best_hit=True) == "full"
    # with a DATE nothing changes
    dated = it.AlbumIn("toe", "toe", "For Long Tomorrow", "2013-10-16", tr)
    assert it.confidence(dated, "2013-10-16", 3) == "full" and it.confidence(dated, "2014-01-01", 3, title="For Long Tomorrow") == "low"


def test_no_date_discogs_release_is_full_and_says_the_date_was_not_checked(monkeypatch):
    combined = ["春の歌 (Spring Song)", "夜の窓 (Window at Night)", "終わりの朝 (Morning of the End)"]
    use(monkeypatch, empty_mb, jyocho({7002: _rel(7002, "US", "File", "Bandcamp", "", combined)}))
    album, tags = jyocho_album("")
    res = go(album, tags, token="T")
    rel = next(r for r in res["release_candidates"] if r["source"] == "discogs")
    assert rel["confidence"] == "full" and rel["date_checked"] is False
    t1 = field(res, "TITLE", "春の歌")
    assert t1["recommended"] == 0 and t1["candidates"][0]["value"] == "Spring Song"


def test_toe_latin_album_with_japanese_tracks_recommends_every_track(monkeypatch):
    """The owner's «For Long Tomorrow»: the album is already Latin, only the tracks are Japanese. iTunes is an
    official, full-confidence match: every track row has a recommended value (and no stored one, so the review
    preselects them)."""
    titles_jp = ["回想増えた", "昨夜", "去る"]
    titles_en = ["New Reminiscences", "Last Night", "Leave"]

    def route(url: str) -> Any:
        u = urlsplit(url)
        if u.netloc != "itunes.apple.com":
            return None
        q = _q(url)
        if u.path == "/search":
            return {"results": [{"wrapperType": "artist", "artistId": 5, "artistName": "toe"}]}
        if q["entity"] == "album":
            return {"results": [{"wrapperType": "artist", "artistId": 5}, {
                "wrapperType": "collection", "collectionId": 9, "artistName": "toe", "collectionName": "For Long Tomorrow",
                "releaseDate": "2013-10-16T07:00:00Z", "trackCount": 3}]}
        return {"results": [{"wrapperType": "collection", "collectionId": 9}] + [
            {"wrapperType": "track", "discNumber": 1, "trackNumber": n, "trackName": t, "trackTimeMillis": 300000,
             "artistName": "toe"} for n, t in enumerate(titles_en, 1)]}

    use(monkeypatch, route, empty_mb)
    tr = [it.TrackIn(i, 1, i, 300.0, t) for i, t in enumerate(titles_jp, 1)]
    album = it.AlbumIn("toe", "toe", "For Long Tomorrow", "2013-10-16", tr)
    tags = {t.id: {"ARTIST": ["toe"], "ALBUMARTIST": ["toe"], "ALBUM": ["For Long Tomorrow"], "TITLE": [t.title]} for t in tr}
    res = go(album, tags)
    rows = [f for f in res["fields"] if f["tag"] == "TITLE"]
    assert [f["recommended"] for f in rows] == [0, 0, 0] and all(f["existing"] is None for f in rows)
    assert all(f["candidates"][0]["confidence"] == "full" for f in rows)
    assert field(res, "ALBUM", "For Long Tomorrow")["candidates"] == []  # Latin and identical: nothing to offer
