"""Origin-controlled, loopback-only tests of the streaming preparation pipeline."""
from __future__ import annotations

import hashlib
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import jpeg_bytes
from test_cover_search import BIG, album, open_ws, search

from flacflow.core import cover_search, covers


@pytest.fixture
def catalog(monkeypatch):
    visits = Counter()
    gate, waiting = threading.Event(), threading.Event()

    class Catalog(BaseHTTPRequestHandler):
        def do_GET(self):
            visits[self.path] += 1
            if self.path == "/404":
                self.send_error(404)
                return
            if self.path in ("/redirect", "/blocked"):
                self.send_response(302)
                self.send_header("Location", "/one" if self.path == "/redirect" else "https://invalid.invalid/")
                self.end_headers()
                return
            self.send_response(200)
            data = BIG if self.path != "/changed" or visits[self.path] == 1 else jpeg_bytes()
            if self.path == "/corrupt":
                data = data[:-50]
            self.send_header("Content-Length", str(len(data) + (10 if self.path == "/interrupted" else 0)))
            self.end_headers()
            if self.path == "/slow":
                self.wfile.write(data[:-1])
                waiting.set()
                gate.wait(5)
                self.wfile.write(data[-1:])
            else:
                self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Catalog)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/"
    monkeypatch.setattr(cover_search, "host_allowed", lambda provider, url: provider == "caa" and url.startswith(base))

    def result(*args, **kwargs):
        return {"errors": [], "candidates": [
            {"provider": "caa", "id": path, "full_url": base + path} for path in
            ("one", "slow", "two", "404", "redirect", "blocked", "interrupted", "changed", "corrupt")
        ]}

    monkeypatch.setattr(cover_search, "search", result)
    try:
        yield visits, waiting, gate
    finally:
        gate.set()
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.fixture
def prepared(client, library, catalog):
    open_ws(client)
    root = f"/api/albums/{album(client)['id']}"
    data = search(client, album(client)["id"]).json()
    ids = {c["id"]: c["candidate_id"] for c in data["candidates"]}
    paths = {name: root + "/cover-search/candidates/" + token for name, token in ids.items()}
    return root, ids, paths, data["review_revision"]


def test_progress_duplicate_cache_and_single_commit(client, prepared, catalog, settings):
    root, ids, paths, revision = prepared
    calls, waiting, gate = catalog
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, paths["slow"] + "/prepare")
        assert waiting.wait(4)
        second = pool.submit(client.post, paths["slow"] + "/prepare")
        result = client.post(paths["one"] + "/prepare").json()
        assert result["sha256"] == hashlib.sha256(BIG).hexdigest()
        assert result["bytes"] == len(BIG) and result["width"] == 600
        assert not first.done()
        gate.set()
        assert first.result().json() == second.result().json() == result
    assert client.post(paths["two"] + "/prepare").json() == result
    assert client.post(paths["one"] + "/prepare").json() == result
    assert len({a.path for a in client.app.state.artwork.cache.values()}) == 1
    image = paths["one"] + "/image?sha256=" + result["sha256"]
    assert client.get(image + "&preview=true").status_code == 200
    assert client.get(image).content == BIG
    selection = {"candidate_id": ids["one"], "provider": "caa", "sha256": result["sha256"]}
    review = {"revision": revision, "cover": selection}
    response = client.post(root + "/metadata-review/apply", json=review)
    assert response.status_code == 200, response.text
    assert (settings.pictures_dir / (result["sha256"] + ".jpg")).read_bytes() == BIG
    assert calls == {"/one": 1, "/two": 1, "/slow": 1}
    assert client.delete("/api/workspace", params={"discard": "true"}).status_code == 204
    assert not client.app.state.artwork.root.exists()


def test_detached_or_changed_candidate_must_be_reconfirmed(client, prepared, catalog):
    root, ids, paths, _ = prepared
    url = paths["changed"]
    first = client.post(url + "/prepare").json()
    selection = {"candidate_id": ids["changed"], "provider": "caa", "sha256": first["sha256"]}
    other = f"/api/albums/{album(client, 'Blue')['id']}/cover-search/apply"
    assert client.post(other, json=selection).status_code == 409
    cache = client.app.state.artwork
    asset = next(iter(cache.cache.values()))
    asset.path.unlink()
    assert client.post(root + "/cover-search/apply", json=selection).status_code == 409
    second = client.post(url + "/prepare").json()
    assert second["sha256"] != first["sha256"]
    assert client.post(root + "/cover-search/apply", json=selection).status_code == 409
    selection["sha256"] = second["sha256"]
    assert client.post(root + "/cover-search/apply", json=selection).status_code == 200
    assert catalog[0]["/changed"] == 2


def test_failed_downloads_do_not_publish_and_permissions_are_rechecked(client, prepared, catalog, monkeypatch):
    root, _, paths, _ = prepared
    for name in ("404", "blocked", "interrupted", "corrupt"):
        assert client.post(paths[name] + "/prepare").status_code in (422, 502)
    cache = client.app.state.artwork
    assert not cache.cache
    assert not any(p.is_file() for p in cache.root.rglob("*"))
    assert client.post(paths["redirect"] + "/prepare").status_code == 200
    monkeypatch.setattr(covers, "MAX_IMAGE_BYTES", 10)
    assert client.post(paths["two"] + "/prepare").status_code == 422
    assert client.post(root + "/cover-search/candidates/unknown/prepare").status_code == 409
    ticket = cache.issue(next(iter(cache.cache))[0], album(client)["id"], "itunes", "https://invalid.invalid")
    assert client.post(root + "/cover-search/candidates/" + ticket + "/prepare").status_code == 422


def test_expiry_pins_and_cancellation(client, prepared, catalog):
    _, ids, paths, _ = prepared
    cache = client.app.state.artwork
    result = client.post(paths["one"] + "/prepare").json()
    digest = result["sha256"]
    assert client.post(paths["one"] + "/pin", params={"sha256": digest}).status_code == 200
    next(iter(cache.cache.values())).expires = 0
    cache._prune()
    assert cache.cache
    assert client.post(paths["one"] + "/pin").status_code == 200
    cache._prune()
    assert not cache.cache
    ticket = cache.tickets[ids["slow"]]
    task = cache.start(ticket)
    assert catalog[1].wait(4)
    cache.leave(ticket, task)
    catalog[2].set()
    with pytest.raises(TimeoutError):
        task.future.result(timeout=3)
    assert not cache.cache


def test_source_image_verified_hash_must_match_import(client, library):
    open_ws(client)
    image = client.get(f"/api/albums/{album(client, 'Blue')['id']}/images").json()[0]
    response = client.get("/api/source-image", params={"path": image["path"], "verified": True})
    digest = response.headers["X-Image-SHA256"]
    assert digest == hashlib.sha256(response.content).hexdigest()
    assert client.post("/api/pictures/import", json={"path": image["path"], "sha256": digest}).status_code == 201
    assert client.post("/api/pictures/import", json={"path": image["path"], "sha256": "wrong"}).status_code == 409


def test_decode_limit():
    with pytest.raises(covers.CoverError):
        covers.inspect_image(BIG, max_pixels=100)
