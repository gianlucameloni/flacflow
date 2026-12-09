"""DESIGN 18.2: online cover search (no real network: the HTTP layer is replaced by canned answers)."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest
from conftest import hash_tree, jpeg_bytes, wait_loaded
from PIL import Image

from flacflow.core import cover_search as cs

IT_ART = "https://is1-ssl.mzstatic.com/image/thumb/Music/abc/100x100bb.jpg"
IT_FULL = "https://is1-ssl.mzstatic.com/image/thumb/Music/abc/3000x3000bb.jpg"
DZ_XL = "https://cdn-images.dzcdn.net/images/cover/xyz/1000x1000-000000-80-0-0.jpg"
CAA_IMG = "https://coverartarchive.org/release/m1/11-original.jpg"
BIG = jpeg_bytes((10, 120, 220), (600, 600))


def j(obj) -> tuple[int, None, bytes]:
    return 200, None, json.dumps(obj).encode()


class FakeNet:
    """Routes by URL prefix; the value is a ``(status, location, body)`` tuple or an exception."""

    def __init__(self) -> None:
        self.routes: dict[str, object] = {}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, url: str, ua: str, limit: int):
        self.calls.append((url, ua))
        for prefix, answer in self.routes.items():
            if url.startswith(prefix):
                if isinstance(answer, BaseException):
                    raise answer
                status, loc, body = answer  # type: ignore[misc]
                return status, loc, body[: limit + 1]
        raise urllib.error.URLError("no route: " + url)


@pytest.fixture
def net(monkeypatch):
    n = FakeNet()
    monkeypatch.setattr(cs, "_http_open", n)
    monkeypatch.setattr(cs, "_throttle_musicbrainz", lambda: None)
    return n


def itunes_ok(net, tracks=4, name="Night", artist="Yuki"):
    net.routes[cs.ITUNES_URL] = j(
        {
            "results": [
                {
                    "collectionId": 1,
                    "collectionName": name,
                    "artistName": artist,
                    "releaseDate": "2019-05-01T07:00:00Z",
                    "trackCount": tracks,
                    "artworkUrl100": IT_ART,
                }
            ]
        }
    )


def deezer_ok(net, tracks=4, title="Night", artist="Yuki"):
    net.routes[cs.DEEZER_URL] = j(
        {
            "data": [
                {
                    "id": 7,
                    "title": title,
                    "artist": {"name": artist},
                    "nb_tracks": tracks,
                    "cover_medium": DZ_XL.replace("1000x1000", "250x250"),
                    "cover_xl": DZ_XL,
                }
            ]
        }
    )


def caa_ok(net, tracks=4):
    net.routes[cs.MUSICBRAINZ_URL] = j(
        {
            "releases": [
                {"id": "m1", "title": "Night", "artist-credit": [{"name": "Yuki"}], "date": "2018", "track-count": tracks},
                {"id": "m2", "title": "Night", "artist-credit": [{"name": "Yuki"}], "date": "2018", "track-count": tracks},
            ]
        }
    )
    net.routes[cs.CAA_URL + "m1"] = j(
        {
            "images": [
                {"front": False, "image": "http://coverartarchive.org/release/m1/back.jpg", "thumbnails": {}},
                {
                    "front": True,
                    "image": "http://coverartarchive.org/release/m1/11-original.jpg",
                    "thumbnails": {"500": "http://coverartarchive.org/release/m1/11-500.jpg"},
                },
            ]
        }
    )
    net.routes[cs.CAA_URL + "m2"] = urllib.error.HTTPError(cs.CAA_URL + "m2", 404, "nf", {}, None)  # type: ignore[arg-type]


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    return wait_loaded(client)


def album(client, name="Night"):
    return {a["folder_name"]: a for a in client.get("/api/albums").json()}[name]


def search(client, aid, q=""):
    return client.get(f"/api/albums/{aid}/cover-search", params={"q": q} if q else None)


# ------------------------------------------------------------------ providers


def test_providers_parse_and_user_agent(client, library, net):
    itunes_ok(net)
    deezer_ok(net)
    caa_ok(net)
    open_ws(client)
    a = album(client)
    r = search(client, a["id"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["errors"] == []
    by = {c["provider"]: c for c in body["candidates"]}
    assert set(by) == {"itunes", "deezer", "caa"}
    assert by["itunes"]["full_url"] == IT_FULL and by["itunes"]["thumb_url"].endswith("300x300bb.jpg")
    assert by["itunes"]["year"] == "2019" and by["itunes"]["tracks"] == 4 and by["itunes"]["exact"] is False
    assert (by["deezer"]["width"], by["deezer"]["exact"]) == (1000, True)
    assert by["deezer"]["full_url"] == DZ_XL
    assert by["caa"]["full_url"] == CAA_IMG  # http normalised to https
    assert by["caa"]["thumb_url"].endswith("11-500.jpg") and by["caa"]["year"] == "2018"
    assert body["current"]["width"] == 64
    # query built from the tags; same User-Agent for every request, project URL included
    assert any("term=Yuki+Night" in u or "term=Artist+Night" in u or "Night" in u for u, _ in net.calls)
    uas = {ua for _, ua in net.calls}
    assert uas == {"FlacFlow/0.0.0-dev ( https://github.com/gianlucameloni/flacflow )"}
    # the MusicBrainz query is structured
    mb = next(u for u, _ in net.calls if u.startswith(cs.MUSICBRAINZ_URL))
    assert "release%3A%22Night%22" in mb and "artist%3A%22" in mb


def test_free_text_override(client, library, net):
    itunes_ok(net)
    open_ws(client)
    search(client, album(client)["id"], "some other words")
    assert any("term=some+other+words" in u for u, _ in net.calls)
    dz = next(u for u, _ in net.calls if u.startswith(cs.DEEZER_URL))
    assert "some+other+words" in dz and "artist%3A" not in dz


def test_one_provider_failing_keeps_the_others(client, library, net):
    itunes_ok(net)
    net.routes[cs.DEEZER_URL] = TimeoutError()
    net.routes[cs.MUSICBRAINZ_URL] = urllib.error.HTTPError(cs.MUSICBRAINZ_URL, 503, "x", {}, None)  # type: ignore[arg-type]
    open_ws(client)
    body = search(client, album(client)["id"]).json(raw=True)
    assert [c["provider"] for c in body["candidates"]] == ["itunes"]
    errs = {e["provider"]: e["error"] for e in body["errors"]}
    assert errs["deezer"]["code"] == "cover_search.timeout"
    assert errs["caa"]["code"] == "cover_search.http" and errs["caa"]["params"]["code"] == 503
    # garbage JSON is an error entry too, not a 500
    net.routes[cs.ITUNES_URL] = (200, None, b"<html>")
    body = search(client, album(client)["id"]).json(raw=True)
    assert {e["provider"] for e in body["errors"]} == {"itunes", "deezer", "caa"}
    assert next(e for e in body["errors"] if e["provider"] == "itunes")["error"]["code"] == "cover_search.bad_response"


def test_hosts_outside_the_allow_list_are_not_offered(client, library, net):
    net.routes[cs.ITUNES_URL] = j(
        {"results": [{"collectionId": 1, "collectionName": "Night", "artistName": "Yuki",
                      "artworkUrl100": "https://evil.example/100x100bb.jpg"}]}
    )
    open_ws(client)
    assert search(client, album(client)["id"]).json()["candidates"] == []


def test_order_and_tracks_mismatch(client, library, net):
    # iTunes: right title and artist but a different track count; Deezer: other title, right count
    itunes_ok(net, tracks=12)
    deezer_ok(net, tracks=4, title="Night (Deluxe)", artist="Yuki")
    caa_ok(net, tracks=4)
    open_ws(client)
    body = search(client, album(client)["id"]).json(raw=True)
    c = body["candidates"]
    assert [x["provider"] for x in c] == ["caa", "deezer", "itunes"]  # mismatch last; then exact-title first
    assert [x["tracks_mismatch"] for x in c] == [False, False, True]


def test_exact_match_before_looser_then_resolution(client, library, net):
    itunes_ok(net, tracks=4, name="Night")
    deezer_ok(net, tracks=4, title="Night", artist="Yuki")
    open_ws(client)
    body = search(client, album(client)["id"]).json(raw=True)
    # artist tag is "Yuki" here: both match equally, bigger (itunes, up to 3000) first
    assert [x["provider"] for x in body["candidates"]] == ["itunes", "deezer"]


# ------------------------------------------------------------------ apply


def front_hashes(client, aid):
    ts = client.get(f"/api/albums/{aid}/tracks").json()["tracks"]
    return [[p["hash"] for p in t["pictures"] if p["type"] == 3] for t in ts]


def test_apply_sets_front_cover_on_all_tracks_and_undo(client, library, settings, net):
    net.routes[IT_FULL] = (200, None, BIG)
    open_ws(client)
    a = album(client)
    before = hash_tree(settings.source)
    old = front_hashes(client, a["id"])
    r = client.post(f"/api/albums/{a['id']}/cover-search/apply", json={"full_url": IT_FULL, "provider": "itunes"})
    assert r.status_code == 200, r.text
    pic = r.json()["picture"]
    assert (pic["width"], pic["height"]) == (600, 600)
    lab = r.json(raw=True)["changeset"]["label"]
    assert lab["code"] == "cs.cover_online" and lab["params"]["provider"] == "iTunes"
    new = front_hashes(client, a["id"])
    assert len(new) == 4 and all(h == [pic["hash"]] for h in new)
    assert len(client.get("/api/history").json()["items"]) == 1  # ONE changeset
    assert client.post("/api/workspace/undo").status_code == 200
    assert front_hashes(client, a["id"]) == old
    assert hash_tree(settings.source) == before
    img = Image.open(io.BytesIO(client.get(f"/api/pictures/{pic['hash']}?size=0").content))
    assert img.size == (600, 600)


def test_apply_rejects_disallowed_urls(client, library, net):
    open_ws(client)
    aid = album(client)["id"]
    url = f"/api/albums/{aid}/cover-search/apply"
    bad = [
        ("http://127.0.0.1/x.jpg", "itunes"),
        ("https://127.0.0.1/x.jpg", "itunes"),
        ("file:///etc/passwd", "itunes"),
        ("https://example.com/x.jpg", "deezer"),
        ("https://is1-ssl.mzstatic.com.evil.example/x.jpg", "itunes"),
        ("https://evilmzstatic.com/x.jpg", "itunes"),
        ("https://user@is1-ssl.mzstatic.com/x.jpg", "itunes"),
        ("https://is1-ssl.mzstatic.com:8443/x.jpg", "itunes"),
        (IT_FULL, "deezer"),  # a host of another provider
        (IT_FULL, "nope"),
    ]
    for full, provider in bad:
        r = client.post(url, json={"full_url": full, "provider": provider})
        assert r.status_code == 422, (full, provider, r.text)
    assert net.calls == []  # nothing was requested
    assert client.get("/api/history").status_code == 200


def test_apply_checks_every_redirect(client, library, net):
    open_ws(client)
    aid = album(client)["id"]
    url = f"/api/albums/{aid}/cover-search/apply"
    net.routes[IT_FULL] = (302, "http://127.0.0.1:8080/secret.jpg", b"")
    r = client.post(url, json={"full_url": IT_FULL, "provider": "itunes"})
    assert r.status_code == 422 and r.json(raw=True)["detail"]["code"] == "cover_search.host_not_allowed"
    assert [u for u, _ in net.calls] == [IT_FULL]
    # a redirect to an allowed host (coverartarchive -> archive.org) is followed
    net.calls.clear()
    net.routes[CAA_IMG] = (307, "https://ia800000.us.archive.org/1/items/x/11.jpg", b"")
    net.routes["https://ia800000.us.archive.org/"] = (200, None, BIG)
    r = client.post(url, json={"full_url": CAA_IMG, "provider": "caa"})
    assert r.status_code == 200, r.text
    # endless redirects stop after five
    net.calls.clear()
    net.routes["https://cdn-images.dzcdn.net/"] = (302, "https://cdn-images.dzcdn.net/again.jpg", b"")
    r = client.post(url, json={"full_url": DZ_XL, "provider": "deezer"})
    assert r.status_code == 502 and r.json(raw=True)["detail"]["code"] == "cover_search.too_many_redirects"
    assert len(net.calls) == cs.MAX_REDIRECTS + 1


def test_apply_size_limit_invalid_image_and_network_error(client, library, net, monkeypatch):
    open_ws(client)
    aid = album(client)["id"]
    url = f"/api/albums/{aid}/cover-search/apply"
    body = {"full_url": IT_FULL, "provider": "itunes"}
    with monkeypatch.context() as m:
        m.setattr("flacflow.core.covers.MAX_IMAGE_BYTES", 1000)
        net.routes[IT_FULL] = (200, None, b"\xff\xd8" + b"0" * 2000)
        r = client.post(url, json=body)
        assert r.status_code == 422 and r.json(raw=True)["detail"]["code"] == "cover.too_large"
    net.routes[IT_FULL] = (200, None, b"<html>not an image</html>")
    r = client.post(url, json=body)
    assert r.status_code == 422 and r.json(raw=True)["detail"]["code"] == "cover.invalid"
    net.routes[IT_FULL] = urllib.error.URLError("down")
    r = client.post(url, json=body)
    assert r.status_code == 502 and r.json(raw=True)["detail"]["code"] == "cover_search.download_failed"
    # nothing reached the overlay
    assert client.get("/api/history").json()["items"] == []


def test_unknown_album_is_404(client, library, net):
    open_ws(client)
    assert client.get("/api/albums/9999/cover-search").status_code == 404
    r = client.post("/api/albums/9999/cover-search/apply", json={"full_url": IT_FULL, "provider": "itunes"})
    assert r.status_code == 404
