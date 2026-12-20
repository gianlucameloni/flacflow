"""DESIGN 18.2: online cover search (no real network: the HTTP layer is replaced by canned answers)."""

from __future__ import annotations

import io
import json
import urllib.error
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import hash_tree, jpeg_bytes, wait_loaded
from PIL import Image

from flacflow.core import cover_search as cs


def mbid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


CAA_IMG = cs.CAA_URL + mbid(1) + "/11.jpg"
CAA_OTHER = cs.CAA_URL + mbid(2) + "/12.jpg"
CAA_ALT = cs.CAA_GROUP_URL + mbid(11) + "/13.jpg"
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
    monkeypatch.delenv("FLACFLOW_FANART_API_KEY", raising=False)
    n = FakeNet()
    monkeypatch.setattr(cs, "_http_open", n)
    monkeypatch.setattr(cs, "_throttle_musicbrainz", lambda: None)
    return n


def release(n, *, title="Night", artist="Yuki", tracks=4, group=None):
    item = {
        "id": mbid(n), "title": title, "artist-credit": [{"name": artist}], "date": "2018-03-20", "track-count": tracks,
    }
    if group:
        item["release-group"] = {"id": mbid(group), "title": "Night", "first-release-date": "2011-06-01"}
    return item


def musicbrainz(net, *releases):
    net.routes[cs.MUSICBRAINZ_URL] = j({"releases": releases})


def front(url, image_id=11, **extra):
    return {"front": True, "image": url, "id": image_id, **extra}


def archive(net, n, *images, group=False):
    base = cs.CAA_GROUP_URL if group else cs.CAA_URL
    net.routes[base + mbid(n)] = j({"images": images})


def http_error(url, code):
    return urllib.error.HTTPError(url, code, "test error", {}, None)


def open_ws(client):
    assert client.post("/api/workspace/open", json={"path": "Acquisti"}).status_code == 202
    return wait_loaded(client)


def album(client, name="Night"):
    return {a["folder_name"]: a for a in client.get("/api/albums").json()}[name]


def search(client, aid, q=""):
    return client.get(f"/api/albums/{aid}/cover-search", params={"q": q} if q else None)


# ------------------------------------------------------------------ search


def test_caa_editions_then_release_groups_with_provenance_and_dedup(client, library, net):
    musicbrainz(net, release(2, title="Night (Deluxe)", tracks=12, group=12), release(1, group=11), release(3, group=11))
    archive(
        net, 1, {"front": False, "image": CAA_OTHER},
        front(CAA_IMG.replace("https:", "http:"), thumbnails={"500": CAA_IMG.replace("11.jpg", "11-500.jpg")}),
    )
    archive(net, 2, front(CAA_OTHER, "12"))
    archive(net, 3, front("https://archive.org/items/11.jpg"))  # same CAA image ID
    archive(
        net, 11, front("https://archive.org/items/11.jpg"), front(CAA_IMG, 20), front(CAA_ALT, 13),
        group=True,
    )
    group12 = cs.CAA_GROUP_URL + mbid(12)
    net.routes[group12] = http_error(group12, 404)
    open_ws(client)
    r = search(client, album(client)["id"])
    assert r.status_code == 200, r.text
    body = r.json(raw=True)
    assert body["errors"] == []
    covers = body["candidates"]
    assert {c["provider"] for c in covers} == {"caa"}
    assert [c["full_url"] for c in covers] == [CAA_IMG, CAA_OTHER, CAA_ALT]
    assert [c["scope"] for c in covers] == ["release", "release", "release-group"]
    assert [c["tracks_mismatch"] for c in covers] == [False, True, False]
    assert covers[0]["thumb_url"].endswith("11-500.jpg") and covers[0]["year"] == "2018"
    assert covers[2]["tracks"] is None and covers[2]["year"] == "2011" and covers[2]["title"] == "Night"
    assert body["current"]["width"] == 64
    calls = [u for u, _ in net.calls]
    query = parse_qs(urlsplit(calls[0]).query)
    assert query == {"query": ['release:"Night" AND artist:"Yuki"'], "fmt": ["json"], "limit": [str(cs.MAX_RELEASES)]}
    assert {u for u in calls[1:4]} == {cs.CAA_URL + mbid(n) for n in (1, 2, 3)}
    assert sorted(calls[4:]) == [cs.CAA_GROUP_URL + mbid(11), group12]
    assert {ua for _, ua in net.calls} == {"FlacFlow/0.0.0-dev ( https://github.com/gianlucameloni/flacflow )"}


def test_group_fallback_after_missing_and_failing_editions(client, library, net):
    musicbrainz(net, release(1, group=11), release(2, group=11), release(3, group=12), release(4, group=13))
    net.routes[cs.CAA_URL + mbid(1)] = http_error(cs.CAA_URL + mbid(1), 404)
    net.routes[cs.CAA_URL + mbid(2)] = TimeoutError()
    net.routes[cs.CAA_URL + mbid(3)] = (200, None, b"<html>")
    archive(net, 4)
    archive(net, 11, front(CAA_ALT), group=True)
    net.routes[cs.CAA_GROUP_URL + mbid(12)] = http_error(cs.CAA_GROUP_URL + mbid(12), 503)
    archive(net, 13, front(cs.CAA_GROUP_URL + mbid(13) + "/14.jpg", 14), group=True)
    open_ws(client)
    body = search(client, album(client)["id"]).json(raw=True)
    assert [c["scope"] for c in body["candidates"]] == ["release-group", "release-group"]
    assert body["candidates"][0]["full_url"] == CAA_ALT
    assert [e["provider"] for e in body["errors"]] == ["caa"]
    assert body["errors"][0]["error"]["code"] == "cover_search.timeout"


def test_musicbrainz_failure_stays_localized(client, library, net):
    open_ws(client)
    url = cs.MUSICBRAINZ_URL
    net.routes[url] = http_error(url, 503)
    body = search(client, album(client)["id"]).json(raw=True)
    assert body["candidates"] == []
    assert [e["provider"] for e in body["errors"]] == ["musicbrainz"]
    err = body["errors"][0]["error"]
    assert err["code"] == "cover_search.http" and err["params"] == {"code": 503}
    net.routes[url] = (200, None, b"<html>")
    body = search(client, album(client)["id"]).json(raw=True)
    assert body["errors"][0]["error"]["code"] == "cover_search.bad_response"
    assert len(net.calls) == 2  # only MusicBrainz, no archive search


def test_search_bounds_and_skips_bad_mbid(net):
    bad_id = {"id": "../../unexpected", "release-group": {"id": "also-invalid"}}
    musicbrainz(net, bad_id, *(release(n, group=n + 10) for n in range(1, cs.MAX_RELEASES + 2)))
    for n in range(1, cs.MAX_RELEASES):
        archive(net, n, *(front(f"{cs.CAA_URL}{mbid(n)}/{i}.jpg", (n * 100) + i) for i in range(12)))
        archive(net, n + 10, group=True)
    body = cs.search(cs.Query("Yuki", "Night"), 4, "test")
    assert body["errors"] == []
    assert len(body["candidates"]) == (cs.MAX_RELEASES - 1) * cs.MAX_FRONTS_PER_SUBJECT
    assert len(net.calls) == 1 + (cs.MAX_RELEASES - 1) * 2


def test_disallowed_caa_images_and_metadata_redirects(client, library, net):
    musicbrainz(net, release(1), release(2))
    archive(net, 1, front("https://evil.example/11.jpg"), front(CAA_IMG, thumbnails={"500": "https://evil.example/thumb"}))
    net.routes[cs.CAA_URL + mbid(2)] = (302, "https://evil.example/metadata", b"")
    open_ws(client)
    body = search(client, album(client)["id"]).json(raw=True)
    assert [c["full_url"] for c in body["candidates"]] == [CAA_IMG]
    assert body["candidates"][0]["thumb_url"] == CAA_IMG
    assert body["errors"][0]["error"]["code"] == "cover_search.host_not_allowed"
    assert all(urlsplit(url).hostname in {"musicbrainz.org", "coverartarchive.org"} for url, _ in net.calls)


# ------------------------------------------------------------------ apply


def front_hashes(client, aid):
    ts = client.get(f"/api/albums/{aid}/tracks").json()["tracks"]
    return [[p["hash"] for p in t["pictures"] if p["type"] == 3] for t in ts]


def test_apply_sets_front_cover_on_all_tracks_and_undo(client, library, settings, net):
    net.routes[CAA_IMG] = (200, None, BIG)
    open_ws(client)
    a = album(client)
    before = hash_tree(settings.source)
    old = front_hashes(client, a["id"])
    r = client.post(f"/api/albums/{a['id']}/cover-search/apply", json={"full_url": CAA_IMG, "provider": "caa"})
    assert r.status_code == 200, r.text
    pic = r.json()["picture"]
    assert (pic["width"], pic["height"]) == (600, 600)
    lab = r.json(raw=True)["changeset"]["label"]
    assert lab["code"] == "cs.cover_online" and lab["params"]["provider"] == "Cover Art Archive"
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
        ("http://127.0.0.1/x.jpg", "caa"),
        ("https://127.0.0.1/x.jpg", "caa"),
        ("file:///etc/passwd", "caa"),
        ("https://example.com/x.jpg", "caa"),
        ("https://coverartarchive.org.evil.example/x.jpg", "caa"),
        ("https://evilarchive.org/x.jpg", "caa"),
        ("https://user@coverartarchive.org/x.jpg", "caa"),
        ("https://coverartarchive.org:8443/x.jpg", "caa"),
        ("https://is1-ssl.mzstatic.com/x.jpg", "caa"),
        ("https://cdn-images.dzcdn.net/x.jpg", "caa"),
        (CAA_IMG, "itunes"),
        (CAA_IMG, "deezer"),
        (CAA_IMG, "nope"),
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
    net.routes[CAA_IMG] = (302, "http://127.0.0.1:8080/secret.jpg", b"")
    r = client.post(url, json={"full_url": CAA_IMG, "provider": "caa"})
    assert r.status_code == 422 and r.json(raw=True)["detail"]["code"] == "cover_search.host_not_allowed"
    assert [u for u, _ in net.calls] == [CAA_IMG]
    # a redirect to an allowed host (coverartarchive -> archive.org) is followed
    net.calls.clear()
    net.routes[CAA_ALT] = (307, "https://ia800000.us.archive.org/1/items/x/11.jpg", b"")
    net.routes["https://ia800000.us.archive.org/"] = (200, None, BIG)
    r = client.post(url, json={"full_url": CAA_ALT, "provider": "caa"})
    assert r.status_code == 200, r.text
    # endless redirects stop after five
    net.calls.clear()
    net.routes[CAA_OTHER] = (302, CAA_OTHER, b"")
    r = client.post(url, json={"full_url": CAA_OTHER, "provider": "caa"})
    assert r.status_code == 502 and r.json(raw=True)["detail"]["code"] == "cover_search.too_many_redirects"
    assert len(net.calls) == cs.MAX_REDIRECTS + 1


def test_apply_size_limit_invalid_image_and_network_error(client, library, net, monkeypatch):
    open_ws(client)
    aid = album(client)["id"]
    url = f"/api/albums/{aid}/cover-search/apply"
    body = {"full_url": CAA_IMG, "provider": "caa"}
    with monkeypatch.context() as m:
        m.setattr("flacflow.core.covers.MAX_IMAGE_BYTES", 1000)
        net.routes[CAA_IMG] = (200, None, b"\xff\xd8" + b"0" * 2000)
        r = client.post(url, json=body)
        assert r.status_code == 422 and r.json(raw=True)["detail"]["code"] == "cover.too_large"
    net.routes[CAA_IMG] = (200, None, b"<html>not an image</html>")
    r = client.post(url, json=body)
    assert r.status_code == 422 and r.json(raw=True)["detail"]["code"] == "cover.invalid"
    net.routes[CAA_IMG] = urllib.error.URLError("down")
    r = client.post(url, json=body)
    assert r.status_code == 502 and r.json(raw=True)["detail"]["code"] == "cover_search.download_failed"
    # nothing reached the overlay
    assert client.get("/api/history").json()["items"] == []


def test_unknown_album_is_404(client, library, net):
    open_ws(client)
    assert client.get("/api/albums/9999/cover-search").status_code == 404
    r = client.post("/api/albums/9999/cover-search/apply", json={"full_url": CAA_IMG, "provider": "caa"})
    assert r.status_code == 404


# ------------------------------------------------------------------ relevance (unrelated artists are flagged, not dropped)


def test_unrelated_artists_are_flagged_and_last(client, library, net):
    titles = [
        ("WHEN WE ALL FALL ASLEEP, WHERE DO WE GO?", "Billie Eilish"),
        ("Night", "The Yuki!"),
        ("Night (Live)", "Yuki & Friends"),
        ("Spider-Man", "Various Artists"),
        ("Night", "Various Artists"),
    ]
    musicbrainz(net, *(release(i, title=title, artist=artist) for i, (title, artist) in enumerate(titles)))
    for i in range(len(titles)):
        archive(net, i, front(cs.CAA_URL + mbid(i) + f"/{i}.jpg", i))
    open_ws(client)
    body = search(client, album(client)["id"]).json(raw=True)
    flags = {(c["title"], c["artist"]): c["unrelated"] for c in body["candidates"]}
    assert flags == dict(zip(titles, [True, False, False, True, False], strict=True))
    assert [c["unrelated"] for c in body["candidates"]] == [False, False, False, True, True]


def test_free_text_override_drives_query_and_relevance(client, library, net):
    musicbrainz(net, release(1, title="Other", artist="Motion City Soundtrack"))
    archive(net, 1, front(CAA_IMG))
    open_ws(client)
    term = "motion city soundtrack i am the movie"
    body = search(client, album(client)["id"], term).json(raw=True)
    assert body["candidates"][0]["unrelated"] is False
    assert parse_qs(urlsplit(net.calls[0][0]).query)["query"] == [term]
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
    rng.routes[CAA_IMG] = (206, None, jpg[:2000], True)
    rng.routes[CAA_OTHER] = (200, None, png[:100], False)
    rng.routes[CAA_ALT] = (200, None, png, True)
    # a cut file: the header is enough
    res = probe_api(client, ("caa", CAA_IMG), ("caa", CAA_OTHER), ("caa", CAA_ALT))
    assert res[0]["width"] == 1425 and res[0]["height"] == 1425 and res[0]["format"] == "jpeg"
    assert res[0]["bytes"] == 2000  # total as reported (Content-Range) for the canned body
    assert res[1]["format"] == "png" and (res[1]["width"], res[1]["height"]) == (900, 900) and res[1]["bytes"] is None
    assert res[2]["bytes"] == len(png) and res[2]["full_url"] == CAA_ALT


def test_probe_asks_for_the_start_only_and_retries_larger(client, rng, monkeypatch):
    # the header does not fit in the first 64 KiB (huge EXIF): the first parse fails, one retry with 256 KiB succeeds
    full = img_bytes("JPEG", (800, 800))

    pad = b"\xff\xe1" + (65000).to_bytes(2, "big") + b"\0" * 64998  # a 65 KB APP1 segment before the SOF
    big = full[:2] + pad + pad + full[2:]  # > 128 KiB of metadata
    rng.routes[CAA_IMG] = (200, None, big, True)
    res = probe_api(client, ("caa", CAA_IMG))[0]
    assert (res["width"], res["height"]) == (800, 800)
    assert [lim for _, lim in rng.calls] == [cs.PROBE_FIRST, cs.PROBE_RETRY]
    # a normal small file needs one request only
    rng.calls.clear()
    rng.routes[CAA_OTHER] = (200, None, img_bytes("JPEG", (50, 50)), True)
    probe_api(client, ("caa", CAA_OTHER))
    assert rng.calls == [(CAA_OTHER, cs.PROBE_FIRST)]


def test_probe_disallowed_hosts_make_no_request(client, rng):
    bad = [
        ("caa", "http://archive.org/x.jpg"),
        ("caa", "https://127.0.0.1/x.jpg"),
        ("caa", "https://archive.org.evil.example/x.jpg"),
        ("caa", "https://user@archive.org/x.jpg"),
        ("itunes", CAA_IMG),
        ("deezer", CAA_IMG),
        ("nope", CAA_IMG),
    ]
    res = probe_api(client, *bad)
    assert all("error" in r and "width" not in r for r in res)
    assert res[0]["error"]["code"] == "cover_search.host_not_allowed"
    assert res[-1]["error"]["code"] == "cover_search.unknown_provider"
    assert rng.calls == []


def test_probe_redirects_are_checked(client, rng):
    rng.routes[CAA_IMG] = (302, "http://127.0.0.1:8080/secret.jpg", b"", True)
    res = probe_api(client, ("caa", CAA_IMG))[0]
    assert res["error"]["code"] == "cover_search.host_not_allowed"
    assert [u for u, _ in rng.calls] == [CAA_IMG]
    # allowed hop (coverartarchive -> archive.org) is followed
    rng.calls.clear()
    rng.routes[CAA_ALT] = (307, "https://ia800000.us.archive.org/1/x.jpg", b"", True)
    rng.routes["https://ia800000.us.archive.org/"] = (200, None, img_bytes("JPEG", (700, 700)), True)
    res = probe_api(client, ("caa", CAA_ALT))[0]
    assert res["width"] == 700
    # endless redirects
    rng.routes[CAA_OTHER] = (302, CAA_OTHER, b"", True)
    assert probe_api(client, ("caa", CAA_OTHER))[0]["error"]["code"] == "cover_search.too_many_redirects"


def test_probe_cache_hit_and_errors_not_cached(client, rng):
    rng.routes[CAA_IMG] = (200, None, img_bytes("PNG", (320, 320)), True)
    assert probe_api(client, ("caa", CAA_IMG))[0]["width"] == 320
    assert probe_api(client, ("caa", CAA_IMG))[0]["width"] == 320
    assert len(rng.calls) == 1
    rng.routes[CAA_OTHER] = (200, None, b"<html>no</html>", True)
    r = probe_api(client, ("caa", CAA_OTHER))[0]
    assert r["error"]["code"] == "cover_search.probe_failed"
    probe_api(client, ("caa", CAA_OTHER))
    assert len([c for c in rng.calls if c[0] == CAA_OTHER]) == 2  # asked again: errors are not cached
    rng.routes[CAA_ALT] = (200, None, urllib.error.URLError("down"), True)
    assert probe_api(client, ("caa", CAA_ALT))[0]["error"]["code"] == "cover_search.conn_failed"


def test_probe_request_limits(client, rng):
    r = client.post("/api/cover-search/probe", json={"items": [{"provider": "caa", "full_url": CAA_IMG}] * 31})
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


def test_fanart_uses_shared_groups_and_keeps_caa_when_key_fails(client, library, net, monkeypatch):
    from flacflow.core import fanart

    key = "x" * 32
    image = "https://assets.fanart.tv/fanart/music/artist/albumcover/front.jpg"
    monkeypatch.delenv(fanart.ENV, raising=False)
    monkeypatch.setattr(fanart, "_verified", None)
    musicbrainz(net, release(1, group=11), release(2, group=11))
    archive(net, 1, front(CAA_IMG))
    archive(net, 2, front(CAA_IMG))
    archive(net, 11, front(CAA_IMG), group=True)
    open_ws(client)
    aid = album(client)["id"]
    apply_url = f"/api/albums/{aid}/cover-search/apply"
    body = {"full_url": image, "provider": "fanart"}
    calls = []

    def request(group, ua, supplied):
        calls.append(group)
        assert supplied == key
        return 200, json.dumps({"albums": [{
            "release_group_id": group, "albumcover": [{"url": image}, {"url": image}],
        }]}).encode()

    monkeypatch.setattr(fanart, "_request", request)
    assert len(search(client, aid).json()["candidates"]) == 1
    assert client.post(apply_url, json=body).status_code == 403
    assert not calls
    assert client.put("/api/settings/general", json={"fanart_api_key": key}).status_code == 200
    r = search(client, aid)
    assert key not in r.text and calls == [mbid(11)]
    caa, extra = r.json()["candidates"]
    assert caa["provider"] == "caa"
    assert extra["full_url"] == image and extra["scope"] == "release-group"
    assert extra["thumb_url"] == image.replace("/fanart/", "/preview/")
    net.routes[image] = (200, None, BIG)
    applied = client.post(apply_url, json=body)
    assert applied.status_code == 200 and calls == [mbid(11)]
    assert applied.json(raw=True)["changeset"]["label"]["params"]["provider"] == "fanart.tv"
    monkeypatch.setattr(fanart, "_request", lambda *_: (401, key.encode()))
    rejected = search(client, aid)
    assert key not in rejected.text
    assert rejected.json(raw=True)["errors"][0]["error"]["code"] == "fanart.invalid"
    assert [c["provider"] for c in rejected.json()["candidates"]] == ["caa"]
    assert client.post(apply_url, json=body).status_code == 403
    monkeypatch.setattr(fanart, "_request", lambda *_: (404, b""))
    assert search(client, aid).json()["errors"] == []
    monkeypatch.setattr(fanart, "_request", lambda *_: (503, b""))
    assert search(client, aid).json(raw=True)["errors"][0]["error"]["code"] == "fanart.unavailable"


def test_experimental_itunes_art_survives_mb_busy_and_requires_opt_in(client, library, net, monkeypatch):
    from flacflow.core.online import http

    calls = []
    art = "https://is1-ssl.mzstatic.com/image/100x100bb.jpg"
    full = art.replace("100x100", "3000x3000")
    net.routes[cs.MUSICBRAINZ_URL] = http_error(cs.MUSICBRAINZ_URL, 503)
    net.routes[full] = (200, None, BIG)

    def store(ua, **params):
        calls.append(params)
        row = {"collectionId": 123, "collectionName": "Night", "artistName": "Yuki", "artworkUrl100": art}
        return {"results": [row, row, {**row, "collectionId": 456, "artworkUrl100": CAA_IMG}]}

    monkeypatch.setattr(http, "itunes_json", store)
    open_ws(client)
    aid = album(client)["id"]
    url = f"/api/albums/{aid}/cover-search/apply"
    body = {"full_url": full, "provider": "itunes"}
    settings = "/api/settings/general"
    assert client.put(settings, json={"itunes_metadata": True}).status_code == 200
    assert not search(client, aid).json()["candidates"] and not calls
    assert client.post(url, json=body).status_code == 422
    assert client.put(settings, json={"itunes_covers": True, "itunes_metadata": False}).status_code == 200
    result = search(client, aid).json()
    candidate, = result["candidates"]
    assert candidate["full_url"] == full and candidate["store_url"].endswith("/123?app=itunes")
    assert result["errors"][0]["provider"] == "musicbrainz"
    assert client.post(url, json=body).status_code == 200
    assert client.put(settings, json={"itunes_covers": False}).status_code == 200
    assert client.post(url, json=body).status_code == 422
    assert probe_api(client, ("itunes", full))[0]["error"]


def test_market_covers_separate_store_and_release_country(monkeypatch):
    from flacflow.core.online import http

    calls = []

    def store(ua, **params):
        calls.append(params["country"])
        return {"results": [] if len(calls) == 1 else [
            {"collectionId": 88, "collectionName": "Night", "artistName": "Yuki", "trackCount": 4,
             "artworkUrl100": "https://is1-ssl.mzstatic.com/image/100x100bb.jpg"}]}

    def releases(url, *_):
        assert "country:IT" in parse_qs(urlsplit(url).query)["query"][0]
        return {"releases": [
            {"id": mbid(i), "country": country, "title": "Night", "track-count": 4, "artist-credit": [{"name": "Yuki"}]}
            for i, country in [(1, "US"), (2, "IT")]
        ]}

    monkeypatch.setattr(cs, "_get_json", releases)
    monkeypatch.setattr(cs, "_throttle_musicbrainz", lambda: None)
    monkeypatch.setattr(cs, "_caa_fronts", lambda *args: [])
    monkeypatch.setattr(http, "itunes_json", store)
    q = cs.Query("Yuki", "Night")
    assert cs._cover_subjects(q, 4, "", ["IT", "US"])[0][0].mbid == mbid(2)
    result = cs.search(q, 4, "", itunes=True, preferences={"global": ["IT", "US"], "itunes": ["JP", "IT"]})
    assert not result["errors"]
    assert calls == ["jp", "it"]
    assert result["candidates"][0]["store_url"].startswith("https://music.apple.com/it/")
