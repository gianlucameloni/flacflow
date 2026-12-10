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


# ------------------------------------------------------------------ relevance (unrelated artists are flagged, not dropped)


def test_unrelated_artists_are_flagged_and_last(client, library, net):
    net.routes[cs.ITUNES_URL] = j(
        {
            "results": [
                {"collectionId": i, "collectionName": name, "artistName": art, "artworkUrl100": IT_ART.replace("abc", f"a{i}")}
                for i, (name, art) in enumerate(
                    [
                        ("WHEN WE ALL FALL ASLEEP, WHERE DO WE GO?", "Billie Eilish"),
                        ("Night", "The Yuki!"),
                        ("Night (Live)", "Yuki & Friends"),
                        ("Spider-Man", "Various Artists"),
                        ("Night", "Various Artists"),
                    ]
                )
            ]
        }
    )
    open_ws(client)
    body = search(client, album(client)["id"]).json(raw=True)
    flags = {x["title"] + "|" + x["artist"]: x["unrelated"] for x in body["candidates"]}
    assert flags == {
        "WHEN WE ALL FALL ASLEEP, WHERE DO WE GO?|Billie Eilish": True,
        "Night|The Yuki!": False,
        "Night (Live)|Yuki & Friends": False,
        "Spider-Man|Various Artists": True,
        "Night|Various Artists": False,  # compilation, same title
    }
    assert [x["unrelated"] for x in body["candidates"]] == [False, False, False, True, True]


def test_free_text_query_drives_relevance(client, library, net):
    itunes_ok(net, name="Other", artist="Motion City Soundtrack")
    open_ws(client)
    body = search(client, album(client)["id"], "motion city soundtrack i am the movie").json(raw=True)
    assert body["candidates"][0]["unrelated"] is False
    body = search(client, album(client)["id"], "billie eilish").json(raw=True)
    assert body["candidates"][0]["unrelated"] is True


# ------------------------------------------------------------------ probe


def img_bytes(fmt: str, size=(600, 400), **kw) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (30, 90, 160)).save(buf, fmt, **kw)
    return buf.getvalue()


class FakeRange:
    """``_http_range`` stand-in: honours Range (206 + total) or ignores it (200, body cut at the limit)."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple] = {}
        self.calls: list[tuple[str, int]] = []

    def __call__(self, url, ua, limit):
        self.calls.append((url, limit))
        for prefix, (status, loc, body, honour) in self.routes.items():
            if url.startswith(prefix):
                if isinstance(body, BaseException):
                    raise body
                return status, loc, body[:limit], (len(body) if honour is not False else None)
        raise urllib.error.URLError("no route: " + url)


@pytest.fixture
def rng(monkeypatch):
    cs._probe_cache.clear()
    r = FakeRange()
    monkeypatch.setattr(cs, "_http_range", r)
    return r


def probe_api(client, *items):
    r = client.post("/api/cover-search/probe", json={"items": [{"provider": p, "full_url": u} for p, u in items]})
    assert r.status_code == 200, r.text
    return r.json(raw=True)["results"]


def test_probe_partial_jpeg_and_png(client, rng):
    jpg = img_bytes("JPEG", (1425, 1425))
    png = img_bytes("PNG", (900, 900))
    rng.routes[IT_FULL] = (206, None, jpg[:2000], True)
    rng.routes[DZ_XL] = (200, None, png[:100], False)
    rng.routes[CAA_IMG] = (200, None, png, True)
    # a cut file: the header is enough
    res = probe_api(client, ("itunes", IT_FULL), ("deezer", DZ_XL), ("caa", CAA_IMG))
    assert res[0]["width"] == 1425 and res[0]["height"] == 1425 and res[0]["format"] == "jpeg"
    assert res[0]["bytes"] == 2000  # total as reported (Content-Range) for the canned body
    assert res[1]["format"] == "png" and (res[1]["width"], res[1]["height"]) == (900, 900) and res[1]["bytes"] is None
    assert res[2]["bytes"] == len(png) and res[2]["full_url"] == CAA_IMG


def test_probe_asks_for_the_start_only_and_retries_larger(client, rng, monkeypatch):
    # the header does not fit in the first 64 KiB (huge EXIF): the first parse fails, one retry with 256 KiB succeeds
    full = img_bytes("JPEG", (800, 800))

    pad = b"\xff\xe1" + (65000).to_bytes(2, "big") + b"\0" * 64998  # a 65 KB APP1 segment before the SOF
    big = full[:2] + pad + pad + full[2:]  # > 128 KiB of metadata
    rng.routes[IT_FULL] = (200, None, big, True)
    res = probe_api(client, ("itunes", IT_FULL))[0]
    assert (res["width"], res["height"]) == (800, 800)
    assert [lim for _, lim in rng.calls] == [cs.PROBE_FIRST, cs.PROBE_RETRY]
    # a normal small file needs one request only
    rng.calls.clear()
    rng.routes[DZ_XL] = (200, None, img_bytes("JPEG", (50, 50)), True)
    probe_api(client, ("deezer", DZ_XL))
    assert rng.calls == [(DZ_XL, cs.PROBE_FIRST)]


def test_probe_disallowed_hosts_make_no_request(client, rng):
    bad = [
        ("itunes", "http://is1-ssl.mzstatic.com/x.jpg"),
        ("itunes", "https://127.0.0.1/x.jpg"),
        ("deezer", IT_FULL),
        ("itunes", "https://is1-ssl.mzstatic.com.evil.example/x.jpg"),
        ("itunes", "https://user@is1-ssl.mzstatic.com/x.jpg"),
        ("nope", IT_FULL),
    ]
    res = probe_api(client, *bad)
    assert all("error" in r and "width" not in r for r in res)
    assert res[0]["error"]["code"] == "cover_search.host_not_allowed"
    assert res[-1]["error"]["code"] == "cover_search.unknown_provider"
    assert rng.calls == []


def test_probe_redirects_are_checked(client, rng):
    rng.routes[IT_FULL] = (302, "http://127.0.0.1:8080/secret.jpg", b"", True)
    res = probe_api(client, ("itunes", IT_FULL))[0]
    assert res["error"]["code"] == "cover_search.host_not_allowed"
    assert [u for u, _ in rng.calls] == [IT_FULL]
    # allowed hop (coverartarchive -> archive.org) is followed
    rng.calls.clear()
    rng.routes[CAA_IMG] = (307, "https://ia800000.us.archive.org/1/x.jpg", b"", True)
    rng.routes["https://ia800000.us.archive.org/"] = (200, None, img_bytes("JPEG", (700, 700)), True)
    res = probe_api(client, ("caa", CAA_IMG))[0]
    assert res["width"] == 700
    # endless redirects
    rng.routes[DZ_XL] = (302, DZ_XL, b"", True)
    assert probe_api(client, ("deezer", DZ_XL))[0]["error"]["code"] == "cover_search.too_many_redirects"


def test_probe_cache_hit_and_errors_not_cached(client, rng):
    rng.routes[IT_FULL] = (200, None, img_bytes("PNG", (320, 320)), True)
    assert probe_api(client, ("itunes", IT_FULL))[0]["width"] == 320
    assert probe_api(client, ("itunes", IT_FULL))[0]["width"] == 320
    assert len(rng.calls) == 1
    rng.routes[DZ_XL] = (200, None, b"<html>no</html>", True)
    r = probe_api(client, ("deezer", DZ_XL))[0]
    assert r["error"]["code"] == "cover_search.probe_failed"
    probe_api(client, ("deezer", DZ_XL))
    assert len([c for c in rng.calls if c[0] == DZ_XL]) == 2  # asked again: errors are not cached
    rng.routes[CAA_IMG] = (200, None, urllib.error.URLError("down"), True)
    assert probe_api(client, ("caa", CAA_IMG))[0]["error"]["code"] == "cover_search.conn_failed"


def test_probe_request_limits(client, rng):
    r = client.post("/api/cover-search/probe", json={"items": [{"provider": "itunes", "full_url": IT_FULL}] * 31})
    assert r.status_code == 422
    assert probe_api(client) == []


def test_http_range_sends_range_and_reads_total(monkeypatch):
    seen = {}

    class Resp:
        def __init__(self, status, headers, body):
            self.status, self.headers, self._b = status, headers, body

        def read(self, n):
            seen["read"] = n
            return self._b[:n]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Opener:
        def __init__(self, resp):
            self.resp = resp

        def open(self, req, timeout):
            seen["range"] = req.get_header("Range")
            return self.resp

    for resp, total in (
        (Resp(206, {"Content-Range": "bytes 0-65535/123456"}, b"x" * 70000), 123456),
        (Resp(200, {"Content-Length": "999"}, b"x" * 70000), 999),
        (Resp(206, {}, b"x"), None),
    ):
        monkeypatch.setattr(cs.urllib.request, "build_opener", lambda *_a, _r=resp: Opener(_r))
        status, loc, body, tot = cs._http_range("https://x", "ua", 65536)
        assert seen["range"] == "bytes=0-65535" and seen["read"] == 65536 and len(body) <= 65536
        assert tot == total
