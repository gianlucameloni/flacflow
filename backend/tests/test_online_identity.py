"""Remote release identity with fixture responses from MusicBrainz and Discogs."""

from __future__ import annotations

import urllib.error
from urllib.parse import urlsplit

from test_intl_titles import _q, _quiet_network, use  # noqa: F401 - _quiet_network is an autouse fixture
from test_online_fill import DISCOGS_REF, MB_REF, discogs_night, mb_night

from flacflow.core.online import identity as ident

ALTERNATE_ID = "99999999-9999-4999-8999-999999999999"
ALTERNATE_REF = f"musicbrainz:{ALTERNATE_ID}"


def night():
    return ident.AlbumIn("Yuki", "Yuki", "Night", "2020-05-01", [
        ident.TrackIn(i, 1, i, 120.0, f"Track {i}") for i in range(1, 5)
    ])


def mb_editions(url):
    answer = mb_night()(url)
    if answer and "releases" in answer:
        full = answer["releases"][0]
        low = {**full, "id": ALTERNATE_ID, "date": "2021-06-01"}
        return {"releases": [low, full, full]}
    return answer


def test_finds_the_ranked_releases_and_the_chosen_one(monkeypatch):
    net = use(monkeypatch, mb_editions, discogs_night())
    res = ident.find_release(night(), token="test-token")
    assert res.errors == []
    assert [r.ref for r in res.releases] == [MB_REF, ALTERNATE_REF, DISCOGS_REF]
    assert [r.confidence for r in res.releases] == ["full", "low", "full"]
    assert res.chosen is res.releases[0] and res.chosen_by_source["musicbrainz"] is res.chosen
    assert res.chosen_by_source["discogs"] is res.releases[-1]
    assert all(r.date_checked and r.provides is None for r in res.releases)
    assert {urlsplit(url).netloc for url in net.calls} == {"musicbrainz.org", "api.discogs.com"}


def test_release_param_makes_that_release_the_match(monkeypatch):
    use(monkeypatch, mb_editions, discogs_night())
    res = ident.find_release(night(), release=ALTERNATE_REF, token="test-token")
    assert res.chosen is not None and res.chosen.ref == ALTERNATE_REF
    assert res.chosen_by_source["musicbrainz"] is res.chosen


def test_sources_limit_what_is_asked(monkeypatch):
    net = use(monkeypatch, mb_night(), discogs_night())
    res = ident.find_release(night(), sources=("musicbrainz",), token="test-token")
    assert {r.source for r in res.releases} == {"musicbrainz"}
    assert set(res.chosen_by_source) == {"musicbrainz"}
    assert {urlsplit(url).netloc for url in net.calls} == {"musicbrainz.org"}


def test_discogs_is_asked_only_with_a_token(monkeypatch):
    net = use(monkeypatch, mb_night(), discogs_night())
    res = ident.find_release(night())
    assert not net.hosts("api.discogs.com") and "discogs" not in res.chosen_by_source
    res = ident.find_release(night(), token="test-token")
    d = next(r for r in res.releases if r.source == "discogs")
    assert d.ref == DISCOGS_REF and d.confidence == "full" and d.tracks == 4
    headers = [h for url, h in zip(net.calls, net.headers, strict=True) if urlsplit(url).netloc == "api.discogs.com"]
    assert headers and all(h.get("Authorization") == "Discogs token=test-token" for h in headers)


def test_a_failing_source_leaves_other_releases_available(monkeypatch):
    net = use(monkeypatch, mb_night(), discogs_night())
    net.fail["musicbrainz.org"] = urllib.error.URLError("down")
    res = ident.find_release(night(), token="test-token")
    assert [e["source"] for e in res.errors] == ["musicbrainz"] and res.chosen_by_source["musicbrainz"] is None
    assert res.chosen is not None and res.chosen.ref == DISCOGS_REF


def test_on_source_sees_each_answer_and_its_failure_is_that_sources_error(monkeypatch):
    use(monkeypatch, mb_night(), discogs_night())
    seen: list[tuple[str, int, str | None]] = []

    def hook(source, found, chosen):
        seen.append((source, len(found), chosen.ref if chosen else None))
        if source == "musicbrainz":
            raise urllib.error.URLError("boom")

    res = ident.find_release(night(), token="test-token", on_source=hook)
    assert seen == [("musicbrainz", 1, MB_REF), ("discogs", 1, DISCOGS_REF)]
    assert [e["source"] for e in res.errors] == ["musicbrainz"]
    assert res.chosen is not None and res.chosen.ref == MB_REF


def test_query_searches_discogs_free_text_and_changes_musicbrainz_artist_filter(monkeypatch):
    net = use(monkeypatch, mb_night(), discogs_night())
    res = ident.find_release(night(), query="Other Band Night", token="test-token")
    assert [r.ref for r in res.releases] == [MB_REF, DISCOGS_REF]
    assert _q(net.hosts("musicbrainz.org")[0])["query"] == 'release:"Night" AND artist:"Other Band Night" AND tracks:4'
    assert _q(net.hosts("api.discogs.com")[0])["q"] == "Other Band Night"


def test_discogs_uses_free_text_when_the_exact_search_is_empty(monkeypatch):
    discogs = discogs_night()

    def route(url):
        if "release_title" in _q(url):
            return {"results": []}
        return discogs(url)

    net = use(monkeypatch, route)
    res = ident.find_release(night(), sources=("discogs",), token="test-token")
    assert res.chosen is not None and res.chosen.ref == DISCOGS_REF
    search = [_q(url) for url in net.hosts("api.discogs.com") if urlsplit(url).path == "/database/search"]
    assert search[0]["artist"] == "Yuki"
    assert search[1]["q"] == "Yuki Night"


def test_discogs_reissue_uses_its_own_date(monkeypatch):
    def discogs(url):
        if "/database/search" in url:
            return {"results": [{"id": 77, "master_id": 8, "year": 2020}]}
        if "/masters/" in url:
            return {"versions": [{"id": 77, "country": "JP"}, {"id": 78, "country": "US"}]}
        if "/releases/78" in url:
            return discogs_night(date="2024-01-01")(url.replace("/78", "/77"))
        return discogs_night()(url)

    use(monkeypatch, discogs)
    result = ident.find_release(night(), sources=("discogs",), token="test-token")
    assert result.chosen.id == "77"
    assert [(r.id, r.confidence, r.date_matches) for r in result.releases] == [("77", "full", True), ("78", "low", False)]


def test_upc_to_ean_search(monkeypatch):
    use(monkeypatch, mb_night(barcode="0036000291452"))
    found = ident.mb_barcode_releases(night(), "036000291452", "test")
    assert found[0].ref == MB_REF


def test_duration_percent_uses_local_length_for_matching_positions_only():
    from flacflow.core.online import identity as ident

    local = [ident.TrackIn(1, 1, 1, 76.973, "はじめての、東京"), ident.TrackIn(2, 1, 2, 600, "B")]
    remote = [ident.RemoteTrack(1, 1, 79.8, "First View of Tokyo"), ident.RemoteTrack(1, 2, 630, "B")]
    assert all(r["verified"] for r in ident.align_tracks(local, remote))
    assert ident.track_durations_match(ident.positioned_durations(local), remote)
    assert not ident.track_durations_match(ident.positioned_durations(local), remote, 2)
    assert ident.align_tracks(local, remote, 2)[0]["reason"] == "duration_conflict"
    assert ident.duration_matches(20, 19, 5) and not ident.duration_matches(20, 18.99, 5)
    assert not ident.duration_matches(600, 630.01, 5)
    remote[0].number = None
    assert not ident.align_tracks(local, remote)[0]["verified"]
    remote[0].duration = 78
    assert ident.align_tracks(local, remote)[0]["reason"] == "unique_duration"
