import subprocess
import threading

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
