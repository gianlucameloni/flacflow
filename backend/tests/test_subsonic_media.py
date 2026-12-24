from __future__ import annotations

import io
import subprocess
import sys

import anyio
import pytest
from conftest import jpeg_bytes
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis
from PIL import Image
from sqlmodel import Session, select
from starlette.testclient import TestClient
from test_library import add, tagged

from flacflow.core import subsonic_media
from flacflow.core.procgate import ProcessGate
from flacflow.db.models import LibraryTrack


@pytest.fixture
def disc(client, settings, make_flac):
    flac = tagged(make_flac, settings.export_flac / "Music" / "01 Ü.flac")
    mp3 = settings.export_mp3 / "Music" / "01 Ü.mp3"
    mp3.parent.mkdir(parents=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(flac), "-c:a", "libmp3lame", "-b:a", "96k", str(mp3)],
        check=True,
    )
    (flac.parent / "cover.jpg").write_bytes(jpeg_bytes(size=(128, 64)))
    add(client, settings.export_flac)
    add(client, settings.export_mp3)
    return flac, mp3


def _track(session, path):
    return session.exec(select(LibraryTrack).where(LibraryTrack.path == str(path))).one()


def _media(session, settings, method, item_id, preferred="", **params):
    return subsonic_media.media(session, settings, method, {"id": str(item_id), **params}, preferred)


def _get(response, **options):
    return TestClient(response).get("/rest/media", **options)


def test_stream_preferences_and_exact_download(client, settings, disc):
    flac, mp3 = disc
    with Session(client.app.state.engine) as session:
        flac_id, mp3_id = _track(session, flac).id, _track(session, mp3).id
        auto = _media(session, settings, "stream", flac_id)
        preferred = _media(session, settings, "stream", flac_id, "MP3", maxBitRate="0")
        raw = _media(session, settings, "stream", mp3_id, "FLAC", format="raw", maxBitRate="16")
        explicit = _media(session, settings, "stream", mp3_id, "MP3", format="flac")
        download = _media(session, settings, "download", mp3_id, "FLAC")
        limited = _media(session, settings, "stream", flac_id, "FLAC", maxBitRate="96")
    assert _get(auto).content == flac.read_bytes()
    assert _get(preferred).content == _get(raw).content == _get(limited).content == mp3.read_bytes()
    ranged = _get(explicit, headers={"Range": "bytes=0-3"})
    assert ranged.status_code == 206 and ranged.content == b"fLaC"
    original = _get(download)
    assert original.content == mp3.read_bytes()
    assert original.headers["content-disposition"].startswith("attachment; filename*=utf-8''")


def test_transcoding_streams_current_audio_and_honors_bit_rate(client, settings, disc, monkeypatch):
    flac, _ = disc
    engine = client.app.state.engine
    gate = client.app.state.gate
    with Session(engine) as session:
        flac_id = str(_track(session, flac).id)
        mp3 = subsonic_media.media(session, settings, "stream", {"id": flac_id, "maxBitRate": "64"}, "FLAC", gate=gate)
        opus = _media(session, settings, "stream", flac_id, "MP3", format="opus", maxBitRate="48")
    transcoded = _get(mp3)
    assert transcoded.status_code == 200 and transcoded.headers["content-type"] == "audio/mpeg"
    assert "content-length" not in transcoded.headers
    assert MP3(io.BytesIO(transcoded.content)).info.bitrate == 64000
    assert gate.peak == 1 and gate.active == 0
    result = _get(opus)
    assert result.status_code == 200 and result.headers["content-type"] == "audio/ogg"
    assert result.content.startswith(b"OggS") and b"OpusHead" in result.content

    async def no_process(*args, **kwargs):
        pytest.fail("HEAD should not run FFmpeg")

    monkeypatch.setattr(subsonic_media.anyio, "open_process", no_process)
    head = TestClient(mp3).head("/rest/stream")
    assert head.status_code == 200 and head.content == b""
    assert "content-length" not in head.headers


def test_flac_conversion_requires_a_lossless_source(client, settings, make_flac, tmp_path):
    original = tagged(make_flac, tmp_path / "source.flac")
    alac = settings.export_flac / "ALAC" / "01.m4a"
    mp3 = settings.export_mp3 / "MP3" / "01.mp3"
    for path, codec, album in [(alac, "alac", "Lossless"), (mp3, "libmp3lame", "Lossy")]:
        path.parent.mkdir(parents=True)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(original), "-c:a", codec, "-metadata", f"album={album}", str(path)],
            check=True,
        )
    add(client, settings.export_flac)
    add(client, settings.export_mp3)
    with Session(client.app.state.engine) as session:
        alac_id, mp3_id = _track(session, alac).id, _track(session, mp3).id
        converted = _media(session, settings, "stream", alac_id, format="flac")
        fallback = _media(session, settings, "stream", mp3_id, "FLAC")
        with pytest.raises(ValueError, match="lossless_source_required"):
            _media(session, settings, "stream", mp3_id, format="flac")
        with pytest.raises(ValueError, match="maxBitRate"):
            _media(session, settings, "stream", alac_id, format="flac", maxBitRate="64")
    assert _get(converted).content.startswith(b"fLaC")
    assert _get(fallback).content == mp3.read_bytes()


def test_aac_and_vorbis_transcoding(client, settings, disc):
    flac, _ = disc
    with Session(client.app.state.engine) as session:
        flac_id = _track(session, flac).id
        aac = _media(session, settings, "stream", flac_id, "FLAC", format="aac", maxBitRate="64")
        vorbis = _media(session, settings, "stream", flac_id, "MP3", format="ogg")
    adts = _get(aac)
    assert adts.status_code == 200 and adts.headers["content-type"] == "audio/aac"
    assert adts.content[0] == 0xFF and adts.content[1] & 0xF0 == 0xF0
    ogg = _get(vorbis)
    assert ogg.status_code == 200 and ogg.headers["content-type"] == "audio/ogg"
    assert OggVorbis(io.BytesIO(ogg.content)).info.length > 0


def test_cover_reads_folder_and_signed_embedded_art(client, settings, make_flac, tmp_path):
    first = tagged(make_flac, settings.export_flac / "First" / "01.flac", album="First")
    first_cover = first.parent / "cover.jpg"
    first_cover.write_bytes(jpeg_bytes(size=(128, 64)))
    second = make_flac(settings.export_flac / "Second" / "01.flac", [("ALBUM", "Second")], cover=jpeg_bytes())
    reference = tmp_path / "reference"
    settings.reference_roots = str(reference)
    private = tagged(make_flac, reference / "Private" / "01.flac")
    (private.parent / "cover.jpg").write_bytes(jpeg_bytes())
    add(client, settings.export_flac)
    add(client, reference)
    with Session(client.app.state.engine) as session:
        album_id = _track(session, first).album_id
        embedded_id = _track(session, second).album_id
        private_track = _track(session, private)
        folder = _media(session, settings, "getCoverArt", album_id, size="32")
        embedded = _media(session, settings, "getCoverArt", embedded_id, size="20")
        with pytest.raises(KeyError):
            _media(session, settings, "getCoverArt", private_track.album_id)
        with pytest.raises(KeyError):
            _media(session, settings, "stream", private_track.id)
        with pytest.raises(KeyError):
            _media(session, settings, "download", private_track.id)
        second.write_bytes(second.read_bytes() + b"changed")
        with pytest.raises(KeyError):
            _media(session, settings, "getCoverArt", embedded_id)
        with pytest.raises(KeyError):
            _media(session, settings, "download", _track(session, second).id)
        first_cover.unlink()
        first_cover.symlink_to(private.parent / "cover.jpg")
        with pytest.raises(KeyError):
            _media(session, settings, "getCoverArt", album_id)
        settings.export_roots = str(settings.export_mp3)
        with pytest.raises(KeyError):
            _media(session, settings, "stream", _track(session, first).id)
    assert folder.media_type == embedded.media_type == "image/jpeg"
    assert Image.open(io.BytesIO(folder.body)).size == (32, 16)
    assert Image.open(io.BytesIO(embedded.body)).size == (20, 20)


def test_invalid_media_options(client, settings, disc):
    flac, _ = disc
    with Session(client.app.state.engine) as session:
        track = _track(session, flac)
        for options in ({"format": "video"}, {"maxBitRate": "-1"}, {"maxBitRate": "not a number"}):
            with pytest.raises(ValueError):
                _media(session, settings, "stream", track.id, **options)
        with pytest.raises(ValueError):
            _media(session, settings, "getCoverArt", track.album_id, size="0")
        with pytest.raises(ValueError):
            _media(session, settings, "stream", "a/path")
        with pytest.raises(NotImplementedError):
            _media(session, settings, "addToPlaylist", track.id)


def test_disconnect_reaps_transcoder_and_releases_gate(tmp_path, monkeypatch):
    process_handles = []
    gate = ProcessGate(1)
    open_process = anyio.open_process

    async def track_process(*args, **kwargs):
        process = await open_process(*args, **kwargs)
        process_handles.append(process)
        return process

    monkeypatch.setattr(subsonic_media.anyio, "open_process", track_process)
    response = subsonic_media._TranscodeResponse(
        [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(120)"],
        "mp3", lambda: tmp_path / "01.flac", gate, None,
    )

    async def disconnect_after_output():
        output = anyio.Event()

        async def receive():
            await output.wait()
            return {"type": "http.disconnect"}

        async def send(frame):
            if frame["type"] == "http.response.body" and frame["body"]:
                assert gate.active == 1
                output.set()

        with anyio.fail_after(10):
            await response({"type": "http", "method": "GET"}, receive, send)

    anyio.run(disconnect_after_output)
    assert gate.active == 0
    assert len(process_handles) == 1 and process_handles[0].returncode is not None


def test_offline_device_sees_only_selected_exports(client, disc):
    from test_library import refresh
    from test_subsonic import ADMIN, DEVICES, credentials

    flac, mp3 = disc
    with Session(client.app.state.engine) as session:
        hidden, visible = _track(session, flac), _track(session, mp3)
    folders = {f["path"]: f["id"] for f in client.get("/api/library/folders").json()}
    selected = folders[str(mp3.parent.parent)]
    phone, auth = credentials(client, fmt="FLAC")
    client.put(ADMIN, json={"enabled": True})
    url = DEVICES + "/" + phone["username"]

    def get(method, **params):
        return client.get(f"/rest/{method}.view", params=auth | params)

    def call(method, **params):
        return get(method, **params).json()["subsonic-response"]

    playlist = call("createPlaylist", name="Both", songId=[hidden.id, visible.id])["playlist"]
    assert call("star", id=hidden.id)["status"] == "ok"
    options = {"name": "Phone", "format": "FLAC"}
    assert client.put(url, json=options | {"folder_ids": []}).status_code == 422
    assert client.put(url, json=options | {"folder_ids": [9999]}).status_code == 404
    assert client.put(url, json=options | {"folder_ids": [selected]}).is_success
    assert client.put(url, json=options).json()["folder_ids"] == [selected]
    assert call("getUser")["user"]["folder"] == [selected]
    assert [f["id"] for f in call("getMusicFolders")["musicFolders"]["musicFolder"]] == [selected]
    assert call("search3", query="", musicFolderId=folders[str(flac.parent.parent)])["searchResult3"]["song"] == []
    for method in ("getSong", "stream", "download", "star"):
        assert call(method, id=hidden.id)["status"] == "failed"
    for method in ("getAlbum", "getCoverArt"):
        assert call(method, id=hidden.album_id)["status"] == "failed"
    assert call("stream", id=visible.id, format="flac")["status"] == "failed"
    assert call("getStarred2")["starred2"]["song"] == []
    assert call("getPlaylist", id=playlist["id"])["playlist"]["songCount"] == 1
    assert call("deletePlaylist", id=playlist["id"])["error"]["code"] == 50
    assert call("createPlaylist", playlistId=playlist["id"], songId=visible.id)["error"]["code"] == 50

    def snapshot():
        return {s["id"]: s["suffix"] for s in call("search3", query="")["searchResult3"]["song"]}

    first = snapshot()
    assert first == {str(visible.id): "mp3"}
    assert get("download", id=visible.id).content == mp3.read_bytes()
    second = mp3.parent.parent / "New" / "02.mp3"
    second.parent.mkdir()
    second.write_bytes(mp3.read_bytes())
    refresh(client, selected)
    updated = snapshot()
    assert updated.items() >= first.items()
    [added] = updated.keys() - first.keys()
    assert get("download", id=added).content == second.read_bytes()
    assert client.put(url, json=options | {"folder_ids": None}).is_success
    assert call("getPlaylist", id=playlist["id"])["playlist"]["songCount"] == 2
