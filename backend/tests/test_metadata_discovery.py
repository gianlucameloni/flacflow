"""Synthetic release observations. The AFI and JYOCHO shapes are reconstructions,
not additional measurements of user purchases. No real credentials or online calls.
"""
from __future__ import annotations

import io
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import pytest
from test_intl_titles import _q, _quiet_network, use  # noqa: F401
from test_online_fill import BARCODE, MB_ID, MB_REF, mb_night
from test_online_identity import ALTERNATE_ID, night

from flacflow.core import album_context, http_policy, online_fill, tag_formats, tag_schema
from flacflow.core.online import http, identity, itunes
from flacflow.db.models import Track

# Hold a reference to the real adapter. The test only uses the non-redirecting
# opener with its network method replaced.
_open = http._open


def test_authenticated_open_uses_no_redirect_policy_and_rejects_truncation(monkeypatch):
    monkeypatch.setattr(http, "MAX_BYTES", 2)
    monkeypatch.setattr(http_policy.OPENER, "open", lambda req, timeout: io.BytesIO(b"{}X"))
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda *a, **k: pytest.fail("redirecting opener"))
    with pytest.raises(http.ResponseTooLarge):
        _open(http.DISCOGS_URL, {"Authorization": ""})


@pytest.mark.parametrize("code", [429, 503])
def test_retry_and_negative_expiry(monkeypatch, code):
    now = [0]
    delays = []
    monkeypatch.setattr(http, "_monotonic", lambda: now[0])
    monkeypatch.setattr(http, "_sleep", delays.append)
    net = use(monkeypatch, lambda url: {"releases": []})
    net.fail["musicbrainz.org"] = [urllib.error.HTTPError("", code, "", {"Retry-After": "3"}, None)]
    for stamp in (0, 5, http.NEGATIVE_TTL + 1):
        now[0] = stamp
        assert http._json(http.MUSICBRAINZ_URL, "") == {"releases": []}
    assert len(net.calls) == 3 and delays == [3]


def test_simultaneous_identical_requests_use_one_fetch(monkeypatch):
    start, unblock = threading.Event(), threading.Event()

    def respond(url):
        start.set()
        assert unblock.wait(3)
        return {"artists": [1]}

    net = use(monkeypatch, respond)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(http._json, http.MUSICBRAINZ_URL, "")
        assert start.wait(3)
        b = pool.submit(http._json, http.MUSICBRAINZ_URL, "")
        unblock.set()
        assert a.result() == b.result()
    assert len(net.calls) == 1


def test_afi_partial_purchase_preserves_recording_evidence():
    track = Track(
        id=4, original_tags={"TITLE": ["Silver And Cold (Album Version)"], "ISRC": ["USDW10300035"],
                             "LABEL": ["Removed"], "COMMENT": ["private"]},
        current_tags={"TITLE": ["Silver And Cold"], "TRACKNUMBER": ["4/13"], "DATE": ["2003-03-11"]},
    )
    album = album_context.album_in([track])
    assert len(album.tracks) == 1 and album.declared_tracks == 13
    assert album.tracks[0].original_title.endswith("(Album Version)")
    assert album.tracks[0].isrc == "USDW10300035"
    assert "COMMENT" not in album.originals and "LABEL" in album.removed
    remote = [identity.RemoteTrack(1, n, 123, "Track") for n in range(1, 14)]
    assert identity.align_tracks(album.tracks, remote)[0]["remote_index"] == 3
    assert identity.match_tracks(album.tracks, remote[:1]) == {}


def test_product_url_discards_query_and_unknown_origins():
    assert album_context.product_ref("https://music.apple.com/jp/album/a/1273975257?i=7") == "itunes:1273975257"
    assert album_context.product_ref("https://music.apple.com.example.org/jp/album/a/1273975257") is None
    assert album_context.product_ref("https://example.org/release/" + MB_ID) is None


def test_partial_date_and_label_are_never_preselected(monkeypatch):
    use(monkeypatch, mb_night())
    tags = {1: {"BARCODE": [BARCODE], "DATE": ["2003"], "LABEL": ["Other"]}, 2: {}, 3: {}, 4: {}}
    response = online_fill.lookup(night(), tags, "", tag_schema.default_schema(), "year", release=MB_REF, validate=True)
    by_tag = {row["tag"]: row for row in response["fields"]}
    for key in ("DATE", "LABEL"):
        assert not by_tag[key]["ticked"] and "existing_value" in by_tag[key]["reasons"]
        assert by_tag[key]["track_ids"] == [2, 3, 4]
    assert not tag_formats.date_is_valid("2020-99-99")
    assert tag_formats.date_is_valid("unknown")


def test_regional_barcode_collision_needs_choice(monkeypatch):
    def regions(url):
        if urlsplit(url).path.endswith("/release"):
            first = mb_night()(url)["releases"][0]
            return {"releases": [dict(first, country="JP"), dict(first, country="US", id=ALTERNATE_ID)]}
        return mb_night()(url)

    use(monkeypatch, regions)
    result = online_fill.lookup(night(), {1: {"BARCODE": [BARCODE]}}, "", tag_schema.default_schema(), "year")
    assert not result["confirmed"] and not result["fields"]
    assert {r["country"] for r in result["release_candidates"]} == {"US", "JP"}
    assert all("ambiguous_edition" in r["reasons"] for r in result["release_candidates"])


def test_absent_code_is_not_a_barcode_match(monkeypatch):
    def no_code(url):
        answer = mb_night()(url)
        if answer and "releases" in answer:
            for r in answer["releases"]:
                r.pop("barcode")
        return answer

    use(monkeypatch, no_code)
    assert identity.mb_barcode_releases(night(), BARCODE, "") == []


def test_saved_ref_unavailable_does_not_fall_back(monkeypatch):
    use(monkeypatch, mb_night())
    ref = f"musicbrainz:{ALTERNATE_ID}"
    result = online_fill.lookup(night(), {1: {}}, "", tag_schema.default_schema(), "year", release=ref)
    assert result["chosen"] is None and result["unavailable_release"] == ref
    assert result["fields"] == [] and result["release_candidates"][0]["id"] == MB_REF


def test_manual_filters_and_direct_id(monkeypatch):
    def only_direct(url):
        return {"releases": []} if urlsplit(url).path.endswith("/release") else mb_night()(url)

    net = use(monkeypatch, only_direct)
    result, _ = online_fill.identify(night(), None, None, f"artist:A|album:B|id:{MB_REF}", "", "")
    assert result.chosen.ref == MB_REF
    assert any(_q(url).get("query") == 'release:"B" AND artist:"A"' for url in net.calls)


def test_same_artist_and_number_no_date_is_not_confirmation():
    album = night()
    album.date = ""
    assert identity.confidence(album, "2020", 4, title="Other", artist="Yuki") == "low"


def test_reversed_and_repeated_positions_block_transfer():
    tracks = night().tracks[:2]
    remote = [identity.RemoteTrack(1, t.number, t.duration, tracks[1-i].title) for i, t in enumerate(tracks)]
    assert identity.match_tracks(tracks, remote) == {}
    remote[1].number = 1
    assert identity.match_tracks(tracks, remote) == {}


def test_four_disc_compilation():
    tracks = [Track(id=n, current_tags={"TRACKNUMBER": [f"{1+n%25}/25"], "DISCNUMBER": [f"{1+n//25}/4"]})
              for n in range(100)]
    album = album_context.album_in(tracks)
    assert album.declared_tracks == 100 and album.declared_discs == 4
    remote = [identity.RemoteTrack(t.disc, t.number, 100, str(t.id)) for t in album.tracks]
    assert len(identity.match_tracks(album.tracks, remote)) == 100


def test_jyocho_regional_tracks_keep_collection_and_track_dates_separate(monkeypatch):
    def regional(url):
        market = _q(url)["country"]
        return {"results": [
            {"wrapperType": "collection", "collectionId": 1273975257, "releaseDate": "2017-09-13"},
            *[{"wrapperType": "track", "collectionId": 1273975257, "trackId": n + 100,
               "releaseDate": "2017-08-30", "trackNumber": n, "trackName": market + str(n)}
              for n in range(1, 8)],
        ]}

    net = use(monkeypatch, regional)
    jp, native = itunes.regional_tracks("1273975257", "", "JP")
    _, english = itunes.regional_tracks("1273975257", "", "US")
    assert _q(net.calls[0])["lang"] == "ja_jp"
    assert jp["releaseDate"] != native[6].store_date
    assert native[6].store_track_id == english[6].store_track_id and native[6].title != english[6].title


def test_ototoy_comment_is_local_only_and_conflicting_links_suspend_identification(monkeypatch):
    track = Track(
        id=7, original_tags={"COMMENT": ["Purchased: https://ototoy.jp/_/default/p/81287?private=1"],
                             "TOTALTRACKS": ["7"], "TRACKNUMBER": ["7"], "YEAR": ["2017"]},
        current_tags={"ALBUM": ["Song"], "ARTIST": ["JYOCHO"]},
    )
    album = album_context.album_in([track])
    assert (album.store, album.product_id, album.declared_tracks) == ("OTOTOY", "81287", 7)
    assert "COMMENT" not in album.originals and not album.identifiers
    net = use(monkeypatch, lambda url: {"releases": []})
    online_fill.identify(album, None, None, None, "", "")
    assert net.calls and all(not any(value in u for value in ("private", "81287", "ototoy")) for u in net.calls)
    track.current_tags["COMMENT"] = ["https://ototoy.jp/_/default/p/999"]
    album = album_context.album_in([track])
    assert "product" in album.conflicts and not album.product_id and not album.store


def test_compatible_thirteen_track_edition_preferred_to_deluxe(monkeypatch):
    local = identity.AlbumIn("AFI", "AFI", "Sing The Sorrow", "2003-03-11", [
        identity.TrackIn(i, 1, i, 150 + i, "Song " + str(i)) for i in range(1, 14)
    ], declared_tracks=13)

    def releases(url):
        regular = {"id": MB_ID, "title": local.album, "date": local.date, "track-count": 13,
                   "artist-credit": [{"name": "AFI"}]}
        deluxe = dict(regular, id=ALTERNATE_ID, title="Sing The Sorrow (Deluxe)", **{"track-count": 18})
        if urlsplit(url).path.endswith("/release"):
            return {"releases": [deluxe, regular]}
        rec = regular if MB_ID in url else deluxe
        return {**rec, "media": [{"position": 1, "tracks": [
            {"position": i, "length": (150+i) * 1000, "title": "Song " + str(i)}
            for i in range(1, rec["track-count"] + 1)
        ]}]}

    use(monkeypatch, releases)
    result, _ = online_fill.identify(local, None, None, None, "", "")
    assert result.chosen.ref == MB_REF and result.chosen.info["verified_tracks"] == 13
    assert result.releases[1].confidence == "low"


def test_direct_manual_link_extracts_only_product_id(monkeypatch):
    net = use(monkeypatch, mb_night())
    for identifier in (f"https://musicbrainz.org/release/{MB_ID}?private=1", MB_ID):
        result, _ = online_fill.identify(night(), None, None, f"id:{identifier}", "", "")
        assert result.chosen.ref == MB_REF
    assert net.calls and all("private" not in url for url in net.calls)


def test_market_search_combines_countries_and_skips_unneeded_fallback(monkeypatch):
    queries = []

    def regions(url):
        queries.append(_q(url)["query"])
        first = mb_night()(url)["releases"][0]
        return {"releases": [dict(first, country="US"), dict(first, country="JP", id=ALTERNATE_ID)]}

    use(monkeypatch, regions)
    album = night()
    album.markets = {"global": ["US"], "musicbrainz": ["JP", "US"]}
    result = identity.find_release(album)
    assert len(queries) == 1 and "(country:JP OR country:US)" in queries[0]
    assert result.chosen.id == ALTERNATE_ID
    assert identity.find_release(album, release=MB_REF).chosen.id == MB_ID


def test_market_fallback_unrestricted_once(monkeypatch):
    queries = []

    def regions(url):
        queries.append(_q(url)["query"])
        return {"releases": []} if "country:" in queries[-1] else mb_night()(url)

    use(monkeypatch, regions)
    album = night()
    album.markets = {"global": ["IT", "JP"]}
    assert identity.find_release(album).chosen.id == MB_ID
    assert len(queries) == 2 and "country:" not in queries[-1]


def test_discogs_priority_before_detail_budget(monkeypatch):
    requested = []

    def answer(path, token, ua):
        if path.startswith("/database"):
            return {"results": [{"master_id": 1}]}
        if path.startswith("/masters"):
            return {"versions": [{"id": n, "country": "Japan" if n == 7 else "US"} for n in range(1, 8)]}
        requested.append(path)
        return {"title": "Night", "year": 2020, "artists": [{"name": "Yuki"}],
                "tracklist": [{"title": str(n)} for n in range(4)]}

    monkeypatch.setattr(identity, "_discogs_json", answer)
    album = night()
    album.markets = {"global": ["JP", "US"]}
    assert identity.find_release(album, sources=["discogs"], token="test").chosen.id == "7"
    assert requested[0] == "/releases/7" and len(requested) <= identity.MAX_EDITIONS


def test_store_fallback_skips_regions_and_stops_on_match(monkeypatch):
    visits = []

    def answer(ua, **params):
        visits.append(params["country"])
        if params["country"] == "jp" and params["entity"] == "album":
            return [{"collectionId": 87, "collectionName": "Another", "artistName": "Yuki",
                     "trackCount": 4, "releaseDate": "2020-05-01"}]
        if params["country"] == "it" and params["entity"] == "album":
            return [{"collectionId": 88, "collectionName": "Night", "artistName": "Yuki",
                     "trackCount": 4, "releaseDate": "2020-05-01"}]
        return []

    monkeypatch.setattr(itunes, "_records", answer)
    album = night()
    album.markets = {"global": ["XE", "JP", "XW", "IT", "US"]}
    assert itunes.releases(album, ["Yuki"], "")[0].info["store"] == "IT"
    assert visits == ["jp", "jp", "it", "it"]


def test_strict_markets_skip_unlisted_and_unknown_editions(monkeypatch):
    queries = []

    def regions(url):
        queries.append(_q(url)["query"])
        first = mb_night()(url)["releases"][0]
        return {"releases": [first, dict(first, country="JP", id=ALTERNATE_ID)]}

    use(monkeypatch, regions)
    album = night()
    album.markets = {"global": ["US", "XW", "IT"], "strict": True}
    assert not identity.find_release(album).releases
    assert len(queries) == 1 and "(country:US OR country:XW OR country:IT)" in queries[0]
    album.markets["musicbrainz"] = ["JP"]
    assert identity.find_release(album).chosen.id == ALTERNATE_ID

    requested = []

    def answer(path, token, ua):
        if path.startswith("/database"):
            return {"results": [{"master_id": 1}]}
        if path.startswith("/masters"):
            return {"versions": [{"id": 1, "country": "Japan"}, {"id": 2, "country": "Worldwide"}]}
        requested.append(path)
        return {"title": "Night", "year": 2020, "artists": [{"name": "Yuki"}],
                "tracklist": [{"title": str(n)} for n in range(4)]}

    monkeypatch.setattr(identity, "_discogs_json", answer)
    assert identity.find_release(album, sources=["discogs"], token="test").chosen.id == "2"
    assert requested == ["/releases/2"]
    visits = []

    def empty(ua, **params):
        visits.append(params["country"])
        return []

    monkeypatch.setattr(itunes, "_records", empty)
    assert not itunes.releases(album, ["Yuki"], "")
    assert set(visits) == {"us", "it"}
    album.markets["itunes"] = ["XW"]
    assert not itunes.stores(album)
    album.markets["itunes"] = []
    assert itunes.stores(album) == list(itunes.STORES)


def test_refresh_replaces_cached_hit_without_flushing_other_queries(monkeypatch):
    net = use(monkeypatch, lambda url: {"releases": [version]})
    first, other = (http.MUSICBRAINZ_URL + suffix for suffix in ("?q=a", "?q=b"))
    version = 1
    assert http._json(first, "") == http._json(other, "") == {"releases": [1]}
    version = 2
    with http.refresh_catalogs():
        assert http._json(first, "") == {"releases": [2]}
        assert http._json(first, "") == {"releases": [2]}
    assert http._json(first, "") == {"releases": [2]}
    assert http._json(other, "") == {"releases": [1]}
    assert len(net.calls) == 3


def test_itunes_duplicate_prefers_first_store_unless_second_is_stronger(monkeypatch):
    album = night()
    album.markets = {"global": ["US", "JP", "XW"], "strict": True}
    titles = {"us": "Different", "jp": "Different"}

    def records(ua, **params):
        if params["entity"] != "album":
            return []
        return [{"collectionId": 87, "collectionName": titles[params["country"]], "artistName": "Yuki",
                 "trackCount": 4, "releaseDate": "2020-05-01"}]

    monkeypatch.setattr(itunes, "_records", records)
    assert [r.info["store"] for r in itunes.releases(album, ["Yuki"], "")] == ["US"]
    titles["jp"] = "Night"
    assert [r.info["store"] for r in itunes.releases(album, ["Yuki"], "")] == ["JP"]


def test_itunes_manual_title_and_storefront(monkeypatch):
    album = identity.AlbumIn("JYOCHO", "JYOCHO", "碧い家で僕ら暮らす", "2017-09-13", [
        identity.TrackIn(i, 1, i, 180, str(i)) for i in range(1, 8)
    ], markets={"global": ["US", "JP", "XW"], "strict": True})
    title = "Days in the Bluish House"
    calls = []

    def records(ua, **params):
        calls.append((params["country"], params.get("term")))
        return [{"wrapperType": "collection", "collectionId": 1273975257, "collectionName": title,
                 "artistName": "JYOCHO", "trackCount": 7, "releaseDate": "2017-09-13"}]

    monkeypatch.setattr(itunes, "_records", records)
    monkeypatch.setattr(identity, "_mb_releases", lambda *args: [])
    monkeypatch.setattr(itunes, "album_tracks", lambda *args: [])

    def lookup(query, enabled=True):
        calls.clear()
        return online_fill.identify(album, None, None, query, "", "", itunes=enabled)[0].releases

    for prefix, term in [("", title), ("artist:JYOCHO|", "JYOCHO " + title)]:
        assert [r.info["store"] for r in lookup(prefix + "album:" + title)] == ["US"]
        assert calls == [("us", term), ("jp", term)]
    assert not lookup("album:" + title + "|tracks:6")
    assert not lookup("album:" + title, False) and not calls
    for ref in ("itunes:1273975257|store:JP", "https://music.apple.com/jp/album/a/1273975257?i=123"):
        assert [r.info["store"] for r in lookup("id:" + ref)] == ["JP"]
        assert calls == [("jp", None)]
    assert not lookup("id:itunes:1273975257|store:IT") and not calls
    album.markets["strict"] = False
    assert lookup("id:itunes:1273975257|store:IT")[0].info["store"] == "IT"
    assert calls == [("it", None)]
