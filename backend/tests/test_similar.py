import json
import urllib.error
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from sqlmodel import Session
from test_library import add, index, tagged

from flacflow.core import lastfm_suggestions, library_browse
from flacflow.core.export import profiles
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
    assert similar.artists("Künstler", None, [("Études", None)], "test") == {"matched": False, "items": [], "partial": False, "lastfm": None}
    assert similar.albums("Études", "Künstler", None, [], None, "test") == {"matched": False, "items": [], "partial": False, "lastfm": None}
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
    empty = similar.albums("Études", "Künstler", GROUP, [TRACK], SEED, "test")
    assert not empty["items"] and empty["listenbrainz"] == "unavailable"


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


@pytest.fixture
def lastfm(monkeypatch):
    """Fake Last.fm read methods, keyed by method. Records the parameters of each request."""
    monkeypatch.delenv("FLACFLOW_LASTFM_API_KEY", raising=False)
    monkeypatch.setattr(lastfm_suggestions._GATE, "wait", lambda: None)
    answers, calls = {}, []

    def get(url, headers):
        assert url.startswith("https://ws.audioscrobbler.com/2.0/?")
        params = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        calls.append(params)
        answer = answers[params["method"]]
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer(params) if callable(answer) else answer).encode()

    monkeypatch.setattr(lastfm_suggestions, "_get", get)
    return answers, calls


def lastfm_artists(*names):
    return {"similarartists": {"artist": [{"name": name, "mbid": "", "match": "1"} for name in names]}}


def test_artist_lists_merge_only_after_opt_in(client, settings, make_flac, online, lastfm):
    answers, _ = online
    extra, asked = lastfm
    tagged(make_flac, settings.export_flac / "A" / "1.flac", MUSICBRAINZ_ARTISTID=SEED)
    add(client, settings.export_flac / "A")
    answers["similar-artists"] = artist_rows(12)
    extra["artist.getSimilar"] = lastfm_artists("Künstler", "BAND 5", "New", "Band 11", "BAND 5")

    def search(allow=True):
        http.clear_cache()
        result = client.post("/api/library/artists/similar", params={"use_lastfm": allow}, json={"artist": "Künstler"}).json()
        return [(i["artist"], i["sources"]) for i in result["items"]]

    both = ["listenbrainz", "lastfm"]
    assert client.put("/api/lastfm/credentials", json={"api_key": "k" * 32}).is_success
    assert client.get("/api/lastfm").json()["suggestions"] is False
    assert search() == [(f"Band {n}", ["listenbrainz"]) for n in range(10)] and not asked
    assert client.put("/api/lastfm/suggestions", json={"enabled": True}).json()["suggestions"] is True
    assert len(search(False)) == 10 and not asked
    merged = search()
    # High in both, then low in ListenBrainz (12th) but found by both, then the first of a single list.
    assert merged[:4] == [("Band 5", both), ("Band 11", both), ("Band 0", ["listenbrainz"]), ("Band 1", ["listenbrainz"])]
    assert ("New", ["lastfm"]) in merged and len(merged) == 10 and len({name for name, _ in merged}) == 10
    assert asked[0]["artist"] == "Künstler" and set(asked[0]) == {"method", "artist", "limit", "api_key", "format"}


def test_album_ranking_uses_similar_artists_from_lastfm(online, lastfm):
    answers, _ = online
    extra, asked = lastfm
    answers["similar-recordings"] = [
        {"recording_mbid": uid(10 + n), "score": 100 - n, "reference_mbid": TRACK} for n in range(1, 4)]
    answers["metadata/recording"] = {uid(10 + n): recording(20 + n, f"Album {n}", f"Artist {n}", uid(30 + n)) for n in range(1, 4)}
    answers["similar-artists"] = []
    extra["artist.getSimilar"] = lastfm_artists("Artist 3", "Other", "Unknown")
    extra["artist.getTopAlbums"] = lambda params: {
        "Artist 3": {"topalbums": {"album": [{"name": "Album 3"}, {"name": "(null)"}, {"name": "Second"}]}},
        "Other": {"topalbums": {"album": {"name": "Solo"}}},
        "Unknown": {"error": 6, "message": "not found"},
    }[params["artist"]]
    source = lastfm_suggestions.Source("k", "1")

    def search(allow=True):
        http.clear_cache()
        found = similar.albums("Études", "Künstler", GROUP, [TRACK], SEED, "test", source)
        return [(i["album"], i["sources"]) for i in found["items"]]

    assert search() == [
        ("Album 3", ["listenbrainz", "lastfm"]), ("Album 1", ["listenbrainz"]), ("Album 2", ["listenbrainz"]),
        ("Second", ["lastfm"]), ("Solo", ["lastfm"])]
    # Ten albums from the tracks leave no room for popular ones, so Last.fm is asked once.
    answers["similar-recordings"] = [
        {"recording_mbid": uid(10 + n), "score": 100 - n, "reference_mbid": TRACK} for n in range(1, 13)]
    answers["metadata/recording"] = {uid(10 + n): recording(50 + n, f"Album {n}", f"Artist {n}", uid(70 + n)) for n in range(1, 13)}
    asked.clear()
    assert len(search()) == 10 and [call["method"] for call in asked] == ["artist.getSimilar"]


def test_lastfm_list_survives_a_listenbrainz_failure(online, lastfm):
    answers, _ = online
    answers["similar-artists"] = urllib.error.URLError("down")
    lastfm[0]["artist.getSimilar"] = lastfm_artists(*(f"New {n}" for n in range(12)))
    found = similar.artists("Künstler", SEED, [], "test", lastfm_suggestions.Source("k", "1"))
    assert len(found["items"]) == 10 and found["partial"]


@pytest.mark.parametrize(("answer", "problem"), [
    ({"error": 33}, "pro_required"), ({"error": 10}, "suggestion_key"), ({"error": 29}, "rate_limit"),
    (TimeoutError(), "timeout"), (ValueError(), "invalid"),
    (urllib.error.URLError("down"), "unavailable"),
])
def test_lastfm_problems_keep_the_listenbrainz_results(online, lastfm, answer, problem):
    answers, _ = online
    answers["similar-artists"] = artist_rows(2)
    lastfm[0]["artist.getSimilar"] = answer
    found = similar.artists("Künstler", SEED, [], "test", lastfm_suggestions.Source("secret-key", "1"))
    assert len(found["items"]) == 2 and found["lastfm"] == problem and not found["partial"]
    with pytest.raises(lastfm_suggestions.LastfmProblem) as caught:
        lastfm_suggestions.Source("secret-key", "1").similar_artists("Künstler")
    assert "secret-key" not in repr(caught.value) and caught.value.__suppress_context__ is isinstance(answer, Exception)


def test_lastfm_links_need_a_confirmed_name(client, online):
    answers, _ = online
    page = {"relations": [{"url": {"resource": "https://tidal.com/artist/1"}}]}
    answers["ws/2/artist/"] = {"name": "Genesis", **page}
    url = f"/api/library/similar/artist/links?mbid={SEED}&artist="
    assert client.get(url + "genesis").json() == {"tidal": "https://tidal.com/artist/1"}
    assert client.get(url + "Another").json() == {}
    assert client.get("/api/library/similar/artist/links?artist=Genesis").json() == {}
    answers["ws/2/release-group"] = {"release-groups": [group()]}
    answers["ws/2/release?"] = {"releases": [{"relations": [{"url": {"resource": "https://tidal.com/album/2"}}]}]}
    assert client.get("/api/library/similar/album/links", params={"artist": "Künstler", "album": "Études"}).json() == {
        "tidal": "https://tidal.com/album/2"}


def test_legacy_consent_does_not_authorize_merged_searches(client):
    with Session(client.app.state.engine) as session:
        profiles.set_setting(session, "lastfm_suggestions", True)
        assert not lastfm_suggestions.enabled(session)
    state = client.get("/api/lastfm").json()
    assert state["suggestions_review"] and not state["suggestions"]


@pytest.mark.parametrize("extra", [[], [("Echo", None)], [("Echo", uid(102))], [("Echo", uid(101))]])
def test_namesakes_keep_their_own_votes(extra):
    items = [{"artist": "Echo", "id": uid(i), "sources": ["listenbrainz"]} for i in (100, 101)]
    merged = similar._merge_artists(items, extra, "Seed")
    assert len(merged) == 2
    assert [i["id"] for i in merged if "lastfm" in i["sources"]] == ([uid(101)] if extra == [("Echo", uid(101))] else [])


def test_local_matches_preserve_editions_and_reject_conflicts(client, settings, make_flac):
    root = settings.export_flac / "Music"
    for i, artist_id in enumerate((100, 100, 101)):
        tagged(make_flac, root / str(i) / "song.flac", ARTIST="Echo", ALBUMARTIST="Echo",
               MUSICBRAINZ_ARTISTID=uid(artist_id), MUSICBRAINZ_RELEASEGROUPID=uid(200 if i < 2 else 201))
    add(client, root)
    items = [{"artist": "Echo", "album": title, "id": uid(n) if n else None}
             for title, n in [("", 100), ("", 101), ("", None), ("Études", 200), ("Études", 202), ("Études", None)]]
    with Session(client.app.state.engine) as session:
        library_browse.attach_local_albums(session, items)
    assert [len(i["local"]) for i in items] == [2, 1, 0, 2, 0, 0]
    assert "path" not in json.dumps(items)


def test_cancel_before_second_provider(online):
    answers, calls = online
    answers["similar-recordings"] = []
    answers["top-release-groups"] = []

    def check():
        if calls:
            raise RuntimeError("cancel")

    with similar.while_connected(check), pytest.raises(RuntimeError, match="cancel"):
        similar.albums("Seed", "Band", GROUP, [TRACK], SEED, "test")


def test_local_match_without_ids_needs_unique_name_and_title(client, settings, make_flac):
    root = settings.export_flac / "Music"
    tagged(make_flac, root / "1.flac")
    add(client, root)
    first = {"artist": "KÜNSTLER", "album": "études", "id": uid(10)}
    second = {**first, "id": uid(11)}
    with Session(client.app.state.engine) as session:
        library_browse.attach_local_albums(session, [first])
        assert first["local"][0]["title"] == "Études"
        library_browse.attach_local_albums(session, [first, second])
        assert not first["local"] and not second["local"]

@pytest.mark.parametrize("stage", ["match", "recordings", "tracks", "both"])
def test_album_suggestions_when_a_service_fails(client, settings, make_flac, online, lastfm, stage):
    answers, _ = online
    extra, asked = lastfm
    root = settings.export_flac / "Test"
    tags = {"MUSICBRAINZ_ARTISTID": SEED, "MUSICBRAINZ_RELEASEGROUPID": GROUP}
    if stage != "recordings":
        tags["MUSICBRAINZ_TRACKID"] = TRACK
    tagged(make_flac, root / "Song.flac", **({} if stage == "match" else tags))
    add(client, root)
    album = index(client)["items"][0]["id"]
    assert client.put("/api/lastfm/credentials", json={"api_key": "k" * 32}).is_success
    assert client.put("/api/lastfm/suggestions", json={"enabled": True}).json()["suggestions"]
    answers.update({"musicbrainz.org": TimeoutError(), "similar-recordings": TimeoutError(), "similar-artists": []})
    extra["artist.getSimilar"] = {"error": 33} if stage == "both" else lastfm_artists("Another")
    extra["artist.getTopAlbums"] = {"topalbums": {"album": [{"name": "Example"}]}}

    url = f"/api/library/albums/{album}/similar"
    assert not client.post(url).json()["items"] and not asked
    result = client.post(url, params={"use_lastfm": True}).json()
    provider = "musicbrainz" if stage in ("match", "recordings") else "listenbrainz"
    assert result[provider] == "timeout" and result["partial"]
    assert asked[0]["method"] == "artist.getSimilar"
    if stage == "both":
        assert not result["items"] and result["lastfm"] == "pro_required"
    else:
        assert [(i["album"], i["sources"]) for i in result["items"]] == [("Example", ["lastfm"])]


def test_artist_lookup_can_use_lastfm_when_musicbrainz_is_rate_limited(online, lastfm):
    online[0]["musicbrainz.org"] = urllib.error.HTTPError("url", 429, "slow down", {}, None)
    lastfm[0]["artist.getSimilar"] = lastfm_artists("Another")
    result = similar.artists("Band", None, [("Title", None)], "test", lastfm_suggestions.Source("k", "1"))
    assert result["musicbrainz"] == "rate_limit" and result["items"][0]["artist"] == "Another"


def test_album_retains_tagged_recordings_when_musicbrainz_is_down(online):
    answers, _ = online
    answers["musicbrainz.org"] = TimeoutError()
    answers["similar-recordings"] = [{"recording_mbid": uid(11), "score": 5, "reference_mbid": TRACK}]
    answers["metadata/recording"] = {uid(11): recording(21, "One", "A", uid(31))}
    result = similar.albums("Title", "Band", None, [TRACK], None, "test")
    assert result["musicbrainz"] == "timeout" and result["items"][0]["album"] == "One"
