import json
import urllib.error
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from test_library import add, index, tagged

from flacflow.core.online import http, similar


def uid(n):
    return f"00000000-0000-4000-8000-{n:012d}"


SEED, GROUP, TRACK = uid(1), uid(2), uid(3)


@pytest.fixture
def online(monkeypatch):
    """Fake services keyed by a part of the URL. Records every request."""
    http.clear_cache()
    answers, calls = {}, []

    def get(url, headers, data=None):
        calls.append((url, json.loads(data) if data else None))
        for part, answer in answers.items():
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        raise AssertionError(url)

    monkeypatch.setattr(http, "_open", get)
    monkeypatch.setattr(http.cs_, "_throttle_musicbrainz", lambda: None)
    monkeypatch.setattr(similar._GATE, "wait", lambda: None)
    monkeypatch.setattr(http, "_sleep", lambda _: None)
    yield answers, calls
    http.clear_cache()


def group(name="Künstler", title="Études", artist=SEED):
    return {"id": GROUP, "title": title, "primary-type": "Album",
            "artist-credit": [{"name": name, "artist": {"id": artist, "name": name}}]}


def recording(n, title, artist, artist_id):
    return {"artist": {"artists": [{"artist_mbid": artist_id}]},
            "release": {"name": title, "album_artist_name": artist, "release_group_mbid": uid(n)}}


def artist_rows(count):
    return [{"artist_mbid": uid(100 + n), "name": f"Band {n}", "comment": "", "reference_mbid": SEED} for n in range(count)]


def test_similar_albums_add_up_tracks_and_leave_out_the_same_artist(client, settings, make_flac, online):
    answers, calls = online
    root = settings.export_flac / "Private"
    tagged(make_flac, root / "Private.flac", LYRICS="private", MUSICBRAINZ_TRACKID=TRACK, MUSICBRAINZ_ARTISTID=SEED,
           MUSICBRAINZ_RELEASEGROUPID=GROUP)
    add(client, root)
    album = index(client)["items"][0]["id"]
    assert not calls
    scores = {11: 50, 12: 30, 13: 30, 14: 99, 15: 98, 16: 97}
    answers["similar-recordings"] = [
        {"recording_mbid": uid(n), "score": score, "reference_mbid": TRACK} for n, score in scores.items()
    ] + [None, {"recording_mbid": uid(17), "score": 500, "reference_mbid": uid(99)}]
    answers["metadata/recording"] = {
        uid(11): recording(21, "One", "A", uid(31)),
        uid(12): recording(22, "Two", "B", uid(32)), uid(13): recording(22, "Two", "B", uid(32)),
        uid(14): recording(23, "Own", "Künstler", uid(33)),       # same name
        uid(15): recording(24, "Own again", "Trio", SEED),        # same artist ID
        uid(16): recording(25, "Hits", "Various Artists", uid(34)),
    }
    answers["similar-artists"] = artist_rows(1)
    answers["top-release-groups"] = [
        {"release_group_mbid": uid(40), "release_group": {"name": "Single", "type": "Single"}},
        {"release_group_mbid": uid(41), "release_group": {"name": "Known", "type": "Album"}},
    ]
    result = client.post(f"/api/library/albums/{album}/similar").json()
    assert result["matched"]
    assert [(i["album"], i["artist"], i["basis"]) for i in result["items"]] == [
        ("Two", "B", "tracks"), ("One", "A", "tracks"), ("Known", "Band 0", "popular")]
    assert calls[0][1][0]["recording_mbids"] == [TRACK]
    assert not any("private" in json.dumps(call).lower() for call in calls)
    assert client.post("/api/library/albums/999/similar").status_code == 404


def test_similar_artists_find_the_id_through_an_album(client, settings, make_flac, online):
    answers, calls = online
    tagged(make_flac, settings.export_flac / "A" / "1.flac")
    add(client, settings.export_flac / "A")
    answers["musicbrainz.org/ws/2/release-group"] = {"release-groups": [group(), group(title="Other", artist=uid(9))]}
    answers["similar-artists"] = [*artist_rows(12), *artist_rows(1)]
    result = client.post("/api/library/artists/similar", json={"artist": "künstler"}).json()
    assert [i["artist"] for i in result["items"]] == [f"Band {n}" for n in range(10)]
    query = parse_qs(urlsplit(calls[0][0]).query)["query"][0]
    assert "Études" in query and "Künstler" in query
    assert client.post("/api/library/artists/similar", json={"artist": "Nobody"}).status_code == 404


def test_namesakes_are_not_guessed(online):
    answers, calls = online
    answers["release-group"] = {"release-groups": [group(), group(artist=uid(9))]}
    assert similar.artists("Künstler", None, [("Études", None)], "test") == {"matched": False, "items": [], "partial": False}
    assert similar.albums("Études", "Künstler", None, [], None, "test") == {"matched": False, "items": [], "partial": False}
    assert similar.artists("", None, [("", None)], "test")["matched"] is False
    assert all("musicbrainz.org" in unquote(url) for url, _ in calls)


def test_partial_albums_survive_a_failed_fallback(client, online):
    answers, _ = online
    answers["similar-recordings"] = [{"recording_mbid": uid(11), "score": 5, "reference_mbid": TRACK}]
    answers["metadata/recording"] = {uid(11): recording(21, "One", "A", uid(31))}
    answers["similar-artists"] = urllib.error.URLError("down")
    found = similar.albums("Études", "Künstler", GROUP, [TRACK], SEED, "test")
    assert [i["album"] for i in found["items"]] == ["One"] and found["partial"]
    answers["similar-recordings"] = []
    http.clear_cache()
    with pytest.raises(OSError):
        similar.albums("Études", "Künstler", GROUP, [TRACK], SEED, "test")


def test_a_browser_check_is_asked_once_more_and_never_retried_further(online):
    answers, calls = online
    answers["similar-recordings"] = [{"recording_mbid": uid(11), "score": 5, "reference_mbid": TRACK}]
    answers["metadata/recording"] = {uid(11): recording(21, "One", "A", uid(31))}
    answers["similar-artists"] = artist_rows(5)
    answers["top-release-groups"] = b"<!DOCTYPE html><title>Verifying your browser</title>"
    found = similar.albums("Études", "Künstler", GROUP, [TRACK], SEED, "test")
    assert [i["album"] for i in found["items"]] == ["One"] and found["partial"]
    assert sum("top-release-groups" in url for url, _ in calls) == 4  # two artists, twice each


def test_links_accept_only_provider_pages(client, online):
    answers, _ = online

    def rel(url, **extra):
        return {"url": {"resource": url}, **extra}

    good = "https://www.qobuz.com/us-en/album/x/a1"
    player = "https://play.qobuz.com/album/a1"
    answers["musicbrainz.org/ws/2/release?"] = {"releases": [
        {"relations": [rel(good), rel("https://open.spotify.com/album/old", ended=True), rel("https://evilqobuz.com/album/1")]},
        {"relations": [rel("https://open.qobuz.com/album/a1"), rel("https://www.qobuz.com/us-en/album/y/2"), rel("http://tidal.com/album/1"),
                       rel("https://tidal.com/track/1"), rel("https://music.apple.com/us/album/3")]},
    ]}
    assert client.get(f"/api/library/similar/album/{GROUP}/links").json() == {
        "qobuz": player, "itunes": "https://music.apple.com/us/album/3"}
    http.clear_cache()
    answers["offset=100"] = {"release-count": 101, "releases": [
        {"relations": [rel("https://tidal.com/album/9"), rel("https://music.apple.com/it/album/4")]}]}
    answers["musicbrainz.org/ws/2/release?"]["release-count"] = 101
    answers["musicbrainz.org/ws/2/release?"] = answers.pop("musicbrainz.org/ws/2/release?")  # the second page wins
    assert client.get(f"/api/library/similar/album/{GROUP}/links?country=it").json() == {
        "qobuz": player, "itunes": "https://music.apple.com/it/album/4", "tidal": "https://tidal.com/album/9"}
    answers["ws/2/artist/"] = {"relations": [rel("https://www.qobuz.com/us-en/interpreter/a/download-streaming-albums"),
                                             rel("https://www.qobuz.com/us-en/interpreter/a/1"), rel("https://tidal.com/album/1")]}
    assert client.get(f"/api/library/similar/artist/{SEED}/links").json() == {"qobuz": "https://play.qobuz.com/artist/1"}
    assert client.get("/api/library/similar/artist/..%2Fx/links").status_code in (404, 422)
    http.clear_cache()
    answers["ws/2/artist/"] = urllib.error.URLError("down")
    assert client.get(f"/api/library/similar/artist/{SEED}/links").status_code == 503
