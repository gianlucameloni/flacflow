import subprocess
import threading

import numpy as np
import pytest
from conftest import hash_tree
from fastapi import HTTPException
from test_export import open_ws, plan
from test_export_opus_aac_playlists import hist_rows, put_profile

from flacflow.core.export import audition, lossy_encoder


def request_for(pl, dest):
    row = next(item for item in pl["items"] if item["destination"] == dest and not item["errors"])
    return {**{k: pl[k] for k in ("profile_id", "destinations", "album_ids", "token")},
            "track_id": row["track_id"], "destination": dest}


@pytest.mark.parametrize("codec", ["flac", "mp3", "opus", "aac", "alac"])
def test_audition(client, settings, library, codec):
    if codec in ("aac", "opus", "alac") and lossy_encoder.encoder_missing(codec):
        pytest.skip("codec unavailable")
    open_ws(client)
    before = [hash_tree(p) for p in (library, settings.export_flac, settings.export_mp3)]
    dest = codec if codec in ("flac", "mp3") else "opus"
    profile = put_profile(client, opus={"enabled": True, "codec": codec}) if dest == "opus" else None
    pl = plan(client, [dest], profile=profile)
    body = request_for(pl, dest)
    r = client.post("/api/export/plan/audio", json=body)
    if dest == "flac":
        assert r.status_code == 204
        assert "X-Audio-Codec" not in r.headers
    else:
        assert r.status_code == 200, r.content[:300]
        assert r.headers["content-type"] == {"mp3": "audio/mpeg", "opus": "audio/ogg"}.get(codec, "audio/flac")
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "s16le", "-"],
                             input=r.content, capture_output=True, check=True).stdout
        assert pcm
        assert r.headers["X-Audio-Codec"].lower() == codec
        assert int(r.headers["X-Audio-Sample-Rate"]) > 0
    assert r.headers["X-Audio-Source-Codec"] == "FLAC"
    assert r.headers["X-Audio-Transport"].lower() == (codec if codec in ("mp3", "opus") else "flac")
    assert int(r.headers["X-Audio-Source-Rate"]) > 0
    assert float(r.headers["X-Audio-Duration"]) > 0
    assert client.post("/api/export/plan/audio", json={**body, "token": "old"}).status_code == 409
    assert client.post("/api/export/plan/audio", json={**body, "track_id": -1}).status_code == 409
    assert not hist_rows(client)
    assert before == [hash_tree(p) for p in (library, settings.export_flac, settings.export_mp3)]


def test_preview_is_bounded(monkeypatch):
    monkeypatch.setattr(audition, "MAX_BYTES", 20)
    with pytest.raises(HTTPException) as exc:
        audition.render([["ffmpeg", "-version"]], threading.Event())
    assert exc.value.status_code == 413


@pytest.mark.parametrize("codec", ["mp3", "aac", "opus", "alac"])
def test_window_has_aligned_audio_and_no_export(client, settings, codec):
    if codec != "mp3" and lossy_encoder.encoder_missing(codec):
        pytest.skip("codec unavailable")
    track = settings.source / "Acquisti" / "Impulses" / "01 - Marker.flac"
    track.parent.mkdir(parents=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi",
         "-i", r"aevalsrc=if(eq(n\,57000)\,0.9\,0):s=48000:d=5.1",
         "-metadata", "ALBUM=Impulses", "-metadata", "ARTIST=Test", "-metadata", "TITLE=Marker",
         "-metadata", "TRACKNUMBER=1", "-c:a", "flac", str(track)],
        check=True,
    )
    open_ws(client)
    destination = "mp3" if codec == "mp3" else "opus"
    profile = put_profile(client, opus={"enabled": True, "codec": codec}) if destination == "opus" else None
    pl = plan(client, [destination], profile=profile)
    body = request_for(pl, destination)
    assert pl["items"][0]["audition_encoded"]
    window = {"start": 1.0, "length": 0.6, "rate": 48000}
    encoded = client.post("/api/export/plan/audio", json={**body, "window": window})
    assert encoded.status_code == 200, encoded.text[:300] if not encoded.is_success else ""
    original = client.get(f"/api/tracks/{body['track_id']}/audio", params={
        "window_start": 1, "window_rate": 48000, "window_length": 0.6,
    })
    assert original.status_code == 200
    for data in (original, encoded):
        assert data.headers["content-type"] == "audio/wav"
        assert data.headers["X-Audio-Window-Start"] == "1.000000"
    src = np.frombuffer(original.content, dtype="<f4", offset=56)
    dst = np.frombuffer(encoded.content, dtype="<f4", offset=56)
    assert len(src) == len(dst) == 28800
    assert src.argmax() == 9000
    assert abs(int(dst.argmax()) - 9000) <= 2
    assert not hist_rows(client)
    assert not settings.export_mp3.exists() or not list(settings.export_mp3.rglob("*.mp3"))


def test_rejects_comparison_window_above_pcm_limit(monkeypatch):
    monkeypatch.setattr(audition, "MAX_PCM_BYTES", 100)
    preview = audition.Preview([["ffmpeg", "-i", "test.flac"]], "FLAC", "FLAC")
    with pytest.raises(HTTPException) as exc:
        audition.render_window(preview, 0, 1, 48000, 2, threading.Event())
    assert exc.value.status_code == 413
