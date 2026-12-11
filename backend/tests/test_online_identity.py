"""``core.online.identity.find_release``: which remote release is this local album (no candidates, no tag rows).

Same mocked network as ``test_intl_titles`` (answers captured from the real services): nothing here reaches the
internet.
"""

from __future__ import annotations

import urllib.error

from test_intl_titles import (  # noqa: F401 - _quiet_network is an autouse fixture
    _quiet_network,
    album_from,
    discogs,
    itunes,
    musicbrainz,
    use,
)

from flacflow.core.online import identity as ident


def rad():
    album, _ = album_from("rad_songs_jp", "RADWIMPS", "君の名は。", "2016-08-24")
    return album


def uchu():
    album, _ = album_from("uchu_songs_jp", "宇宙コンビニ", "染まる音を確認したら", "2013-10-30")
    return album


def test_finds_the_ranked_releases_and_the_chosen_one(monkeypatch):
    use(monkeypatch, itunes, musicbrainz)
    res = ident.find_release(rad())
    assert res.errors == []
    refs = [r.ref for r in res.releases]
    assert refs[:2] == ["itunes:1434005560", "itunes:1440719364"] and len(refs) == len(set(refs))
    assert [r.source for r in res.releases] == sorted((r.source for r in res.releases), key=ident.SOURCES.index)
    assert res.chosen is not None and res.chosen.ref == "itunes:1434005560" and res.chosen.confidence == "full"
    assert res.chosen_by_source["itunes"] is res.chosen
    assert res.chosen_by_source["musicbrainz"] is not None
    assert {r.confidence for r in res.releases if r.source == "musicbrainz"} == {"full", "low"}
    assert all(r.date_checked for r in res.releases)
    assert all(r.provides is None for r in res.releases)  # what a release provides is the caller's business


def test_release_param_makes_that_release_the_match(monkeypatch):
    use(monkeypatch, itunes, musicbrainz)
    res = ident.find_release(rad(), release="itunes:1440719364")
    assert res.chosen is not None and res.chosen.ref == "itunes:1440719364"
    assert res.chosen_by_source["itunes"] is res.chosen


def test_sources_limit_what_is_asked(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    res = ident.find_release(rad(), sources=("musicbrainz",))
    assert {r.source for r in res.releases} == {"musicbrainz"} and "itunes" not in res.chosen_by_source
    assert net.hosts("musicbrainz.org") and not net.hosts("itunes.apple.com")


def test_discogs_is_asked_only_with_a_token(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz, discogs)
    res = ident.find_release(uchu())
    assert not net.hosts("api.discogs.com") and "discogs" not in {r.source for r in res.releases}
    res = ident.find_release(uchu(), token="SECRET")
    d = next(r for r in res.releases if r.source == "discogs")
    assert d.ref == "discogs:5002" and d.confidence == "full" and d.tracks == 7
    assert all(h.get("Authorization") == "Discogs token=SECRET" for c, h in zip(net.calls, net.headers, strict=False) if "discogs" in c)


def test_a_failing_source_is_an_error_not_a_failure(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    net.fail["itunes.apple.com"] = urllib.error.URLError("down")
    res = ident.find_release(rad())
    assert [e["source"] for e in res.errors] == ["itunes"] and res.chosen_by_source["itunes"] is None
    assert res.chosen is not None and res.chosen.source == "musicbrainz"  # the next source answers


def test_on_source_sees_each_answer_and_its_failure_is_that_sources_error(monkeypatch):
    use(monkeypatch, itunes, musicbrainz)
    seen: list[tuple[str, int, str | None]] = []

    def hook(source, found, chosen):
        seen.append((source, len(found), chosen.ref if chosen else None))
        if source == "musicbrainz":
            raise urllib.error.URLError("boom")

    res = ident.find_release(rad(), on_source=hook)
    assert [s for s, _, _ in seen] == ["itunes", "musicbrainz"]
    assert seen[0][2] == "itunes:1434005560"
    assert [e["source"] for e in res.errors] == ["musicbrainz"]
    assert res.chosen is not None  # the releases survive a failing hook


def test_extra_names_feed_the_itunes_search(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    ident.find_release(rad(), sources=("itunes",), extra_names=["Toaka"])
    terms = [c for c in net.hosts("itunes.apple.com") if "entity=musicArtist" in c]
    assert any("term=Toaka" in c for c in terms) and any("RADWIMPS" in c for c in terms)


def test_query_replaces_the_artist_name(monkeypatch):
    net = use(monkeypatch, itunes, musicbrainz)
    ident.find_release(rad(), query="Other Band")
    assert not any("RADWIMPS" in c for c in net.calls)
    assert any("Other+Band" in c or "Other%20Band" in c for c in net.calls)
