"""Browser playback endpoint (DESIGN 17.3). Template functions: test_template_functions.py."""

from __future__ import annotations

import struct

import pytest
from conftest import hash_tree
from test_cleanup import open_ws
from test_convert_lossless_dsd import wav_album

from flacflow.core import sources
from flacflow.core.paths import UnsafePathError


@pytest.fixture
def ws(client, library):
    open_ws(client)
    return client


def first_track(client) -> dict:
    return client.get("/api/tracks").json()["tracks"][0]


def test_full_response_headers(ws, settings):
    t = first_track(ws)
    r = ws.get(f"/api/tracks/{t['id']}/audio")
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/flac"
    assert r.headers["accept-ranges"] == "bytes"
    assert "private" in r.headers["cache-control"] and "max-age" in r.headers["cache-control"]
    assert r.headers["etag"] and r.headers["last-modified"]
    assert r.content[:4] == b"fLaC"
    assert int(r.headers["content-length"]) == len(r.content)
    assert r.content == sources.resolve_source(settings, t["rel_path"]).read_bytes()


def test_range_start_end(ws):
    t = first_track(ws)
    full = ws.get(f"/api/tracks/{t['id']}/audio").content
    r = ws.get(f"/api/tracks/{t['id']}/audio", headers={"Range": "bytes=4-19"})
    assert r.status_code == 206
    assert r.headers["content-range"] == f"bytes 4-19/{len(full)}"
    assert r.headers["content-length"] == "16"
    assert r.headers["content-type"] == "audio/flac"
    assert r.content == full[4:20]


def test_audio_window_is_seekable_float_wav_and_leaves_files_untouched(ws, settings):
    t = first_track(ws)
    url = f"/api/tracks/{t['id']}/audio"
    rate = t["sample_rate"]
    before = hash_tree(settings.source)
    full = ws.get(url, params={"window_start": 0, "window_rate": rate})
    end = ws.get(url, params={"window_start": 0.1, "window_rate": rate})
    assert full.status_code == end.status_code == 200
    assert end.headers["content-type"] == "audio/wav"
    assert end.headers["x-audio-window-start"] == "0.100000"
    assert end.content[:4] == b"RIFF" and end.content[8:12] == b"WAVE"
    assert struct.unpack_from("<HHI", end.content, 20) == (3, t["channels"], rate)
    assert struct.unpack_from("<I", end.content, 4)[0] == len(end.content) - 8
    stride = 4 * t["channels"]
    assert end.content[56:] == full.content[56 + round(rate * 0.1) * stride:]
    assert hash_tree(settings.source) == before
    assert ws.get(url, params={"window_start": -1}).status_code == 422
    assert ws.get(url, params={"window_start": 0, "window_rate": 999999}).status_code == 422


def test_range_open_ended_and_suffix(ws):
    t = first_track(ws)
    full = ws.get(f"/api/tracks/{t['id']}/audio").content
    n = len(full)
    r = ws.get(f"/api/tracks/{t['id']}/audio", headers={"Range": "bytes=100-"})
    assert r.status_code == 206 and r.headers["content-range"] == f"bytes 100-{n - 1}/{n}"
    assert r.content == full[100:]
    r = ws.get(f"/api/tracks/{t['id']}/audio", headers={"Range": "bytes=-10"})
    assert r.status_code == 206 and r.content == full[-10:]


def test_range_invalid_is_416(ws):
    t = first_track(ws)
    n = len(ws.get(f"/api/tracks/{t['id']}/audio").content)
    r = ws.get(f"/api/tracks/{t['id']}/audio", headers={"Range": f"bytes={n + 10}-"})
    assert r.status_code == 416
    assert r.headers["content-range"] == f"bytes */{n}"
    r = ws.get(f"/api/tracks/{t['id']}/audio", headers={"Range": "bytes=20-10"})
    assert r.status_code == 416


def test_no_csrf_header_needed_and_nothing_written(ws, settings):
    t = first_track(ws)
    before = hash_tree(settings.source)
    assert ws.get(f"/api/tracks/{t['id']}/audio", headers={"Range": "bytes=0-"}).status_code == 206
    assert hash_tree(settings.source) == before
    # only GET/HEAD: a write verb is not routed
    assert ws.post(f"/api/tracks/{t['id']}/audio", headers={"X-FlacFlow": "1"}).status_code == 405


def test_unknown_track_and_no_workspace(client, library):
    assert client.get("/api/tracks/1/audio").status_code in (404, 409)
    open_ws(client)
    assert client.get("/api/tracks/999999/audio").status_code == 404


def test_path_safety_and_missing_file(ws, settings, monkeypatch):
    t = first_track(ws)

    def unsafe(settings, rel):
        raise UnsafePathError("path.unsafe_dotdot")

    monkeypatch.setattr(sources, "resolve_source", unsafe)
    assert ws.get(f"/api/tracks/{t['id']}/audio").status_code == 404
    monkeypatch.undo()
    sources.resolve_source(settings, t["rel_path"]).unlink()
    assert ws.get(f"/api/tracks/{t['id']}/audio").status_code == 404


def test_converted_source_serves_the_staged_flac(client, settings):
    wav_album(settings, "W", 2)
    open_ws(client)
    t = next(x for x in client.get("/api/tracks").json()["tracks"] if x["filename"] == "01.wav")
    r = client.get(f"/api/tracks/{t['id']}/audio")
    staged = sources.resolve_source(settings, t["rel_path"])
    assert r.status_code == 200 and r.headers["content-type"] == "audio/flac"
    assert staged.suffix == ".flac" and settings.staging_dir in staged.parents
    assert r.content == staged.read_bytes() and r.content[:4] == b"fLaC"
    r = client.get(f"/api/tracks/{t['id']}/audio", headers={"Range": "bytes=0-3"})
    assert r.status_code == 206 and r.content == b"fLaC"
    assert not (settings.source / "Acquisti" / "W" / "01.wav").read_bytes().startswith(b"fLaC")
