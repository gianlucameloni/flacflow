from __future__ import annotations

import subprocess
import time
import zipfile
from pathlib import Path

from sqlmodel import Session, select

from flacflow.db.models import SourceAlbumCache
from tests.conftest import jpeg_bytes


def wait_loaded(client, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        ws = client.get("/api/workspace").json()
        if ws["status"] in ("loaded", "error"):
            return ws
        time.sleep(0.05)
    raise AssertionError("workspace did not finish loading")


def _make_mp3(path: Path, artist: str, album: str, year: str = "2022") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.3:sample_rate=44100",
            "-ac",
            "2",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "320k",
            "-metadata",
            f"artist={artist}",
            "-metadata",
            f"album_artist={artist}",
            "-metadata",
            f"album={album}",
            "-metadata",
            f"date={year}",
            "-metadata",
            "genre=Electronic",
            str(path),
        ],
        check=True,
    )
    return path


def test_source_catalog_reads_tags_covers_formats_and_caches(client, settings, make_flac):
    # 1. Tagged multi-disc FLAC album with folder cover
    a1 = settings.source / "Bandcamp" / "Glass Harbor - Tidal Maps"
    for disc in (1, 2):
        make_flac(
            a1 / f"CD{disc}" / "01 Track.flac",
            tags=[
                ("ALBUMARTIST", "Glass Harbor"),
                ("ALBUM", "Tidal Maps"),
                ("DATE", "2023-05-14"),
                ("GENRE", "Ambient"),
                ("TITLE", f"Track {disc}"),
            ],
        )
    (a1 / "cover.jpg").write_bytes(jpeg_bytes())

    # 2. Lossy MP3 album
    a2 = settings.source / "Amazon" / "Lena Moss - Paper Boats"
    _make_mp3(a2 / "01 Folded.mp3", "Lena Moss", "Paper Boats", "2021")

    # 3. Untagged album falling back to folder name ("Artist - Album")
    a3 = settings.source / "Other" / "No Tag Band - Raw Tape"
    make_flac(a3 / "01.flac", tags=[])

    # 4. Standalone ZIP archive
    zpath = settings.source / "Downloads" / "Bonus.zip"
    zpath.parent.mkdir(parents=True, exist_ok=True)
    sample = a1 / "CD1" / "01 Track.flac"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.write(sample, "Bonus/01 Track.flac")

    # 5. Standalone CUE sheet with single-image FLAC (should not duplicate as a normal album)
    cdir = settings.source / "Rips" / "CD Image"
    cdir.mkdir(parents=True, exist_ok=True)
    make_flac(cdir / "image.flac", tags=[])
    (cdir / "album.cue").write_text(
        'REM DATE 2019\nPERFORMER "Cue Performer"\nTITLE "Cue Album"\n'
        'FILE "image.flac" WAVE\n'
        '  TRACK 01 AUDIO\n    TITLE "One"\n    INDEX 01 00:00:00\n',
        encoding="utf-8",
    )

    resp = client.get("/api/source/catalog")
    assert resp.status_code == 200
    data = resp.json()

    albums = {a["path"]: a for a in data["albums"]}
    assert set(albums) == {
        "Bandcamp/Glass Harbor - Tidal Maps",
        "Amazon/Lena Moss - Paper Boats",
        "Other/No Tag Band - Raw Tape",
    }

    gh = albums["Bandcamp/Glass Harbor - Tidal Maps"]
    assert gh["artist"] == "Glass Harbor"
    assert gh["album"] == "Tidal Maps"
    assert gh["year"] == 2023
    assert gh["disc_count"] == 2
    assert gh["track_count"] == 2
    assert gh["source_kind"] == "lossless"
    assert gh["format_label"].startswith("FLAC")
    assert gh["cover_rel"] == "Bandcamp/Glass Harbor - Tidal Maps/cover.jpg"
    assert gh["from_tags"] is True
    assert gh["store"] == "Bandcamp"

    lm = albums["Amazon/Lena Moss - Paper Boats"]
    assert lm["artist"] == "Lena Moss"
    assert lm["album"] == "Paper Boats"
    assert lm["year"] == 2021
    assert lm["source_kind"] == "lossy"
    assert "MP3" in lm["format_label"]
    assert lm["format_rank"] < gh["format_rank"]

    nt = albums["Other/No Tag Band - Raw Tape"]
    assert nt["artist"] == "No Tag Band"
    assert nt["album"] == "Raw Tape"
    assert nt["from_tags"] is False

    assert data["genres"] == ["Ambient", "Electronic"]

    standalone = {s["path"]: s for s in data["standalone"]}
    assert set(standalone) == {"Downloads/Bonus.zip", "Rips/CD Image/album.cue"}
    assert standalone["Downloads/Bonus.zip"]["kind"] == "zip"
    assert standalone["Downloads/Bonus.zip"]["track_count"] == 1
    assert standalone["Rips/CD Image/album.cue"]["kind"] == "cue"
    assert standalone["Rips/CD Image/album.cue"]["artist"] == "Cue Performer"
    assert standalone["Rips/CD Image/album.cue"]["album"] == "Cue Album"
    assert standalone["Rips/CD Image/album.cue"]["year"] == 2019
    assert standalone["Rips/CD Image/album.cue"]["track_count"] == 1

    # Cover thumbnail endpoint + path safety
    thumb = client.get("/api/source/cover", params={"path": gh["cover_rel"]})
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/jpeg"
    assert len(thumb.content) > 100
    assert client.get("/api/source/cover", params={"path": "../secret.jpg"}).status_code == 400

    # Cache populated and stale entry pruned when folder disappears
    engine = client.app.state.engine
    with Session(engine) as s:
        assert len(s.exec(select(SourceAlbumCache)).all()) == 3
    (a3 / "01.flac").unlink()
    a3.rmdir()
    assert len(client.get("/api/source/catalog").json()["albums"]) == 2
    with Session(engine) as s:
        assert len(s.exec(select(SourceAlbumCache)).all()) == 2


def test_multi_folder_workspace_open_and_validation(client, settings, make_flac):
    a1 = settings.source / "Artist A" / "First Album"
    a2 = settings.source / "Artist B" / "Second Album"
    a3 = settings.source / "Artist C" / "Unselected Album"
    make_flac(a1 / "01.flac", tags=[("ALBUMARTIST", "Artist A"), ("ALBUM", "First Album"), ("TITLE", "One")])
    make_flac(a2 / "01.flac", tags=[("ALBUMARTIST", "Artist B"), ("ALBUM", "Second Album"), ("TITLE", "Two")])
    make_flac(a3 / "01.flac", tags=[("ALBUMARTIST", "Artist C"), ("ALBUM", "Unselected Album"), ("TITLE", "Three")])

    # ZIP for validation check
    zpath = settings.source / "Archive.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.write(a1 / "01.flac", "Archive/01.flac")

    # Empty selection rejected
    assert client.post("/api/workspace/open", json={"paths": []}).status_code == 400

    # Mixing ZIP with folder rejected
    mixed = client.post(
        "/api/workspace/open",
        json={"paths": ["Artist A/First Album", "Archive.zip"]},
    )
    assert mixed.status_code == 400
    assert "ZIP" in str(mixed.json()["detail"])

    # Multi-folder open across two artists (plus redundant child pruned cleanly)
    r = client.post(
        "/api/workspace/open",
        json={"paths": ["Artist A", "Artist A/First Album", "Artist B/Second Album"]},
    )
    assert r.status_code == 202
    ws = wait_loaded(client)
    assert ws["status"] == "loaded"
    assert ws["source_roots"] == ["Artist A", "Artist B/Second Album"]
    assert ws["album_count"] == 2
    assert ws["track_count"] == 2

    albums = client.get("/api/albums").json()
    assert {a["name"] for a in albums} == {"First Album", "Second Album"}

    # Catalog hides currently open folders while keeping unselected ones visible
    cat_paths = {a["path"] for a in client.get("/api/source/catalog").json()["albums"]}
    assert cat_paths == {"Artist C/Unselected Album"}

    # Closing workspace makes all albums visible again
    assert client.delete("/api/workspace").status_code == 204
    cat_after = {a["path"] for a in client.get("/api/source/catalog").json()["albums"]}
    assert cat_after == {
        "Artist A/First Album",
        "Artist B/Second Album",
        "Artist C/Unselected Album",
    }


def test_catalog_album_inbox_states_defer_ignore_and_restore(client, settings, make_flac):
    deep = settings.source / "Store" / "Artist" / "Deep Album"
    make_flac(deep / "01.flac", tags=[("ALBUMARTIST", "Artist"), ("ALBUM", "Deep Album"), ("TITLE", "One")])
    rel = "Store/Artist/Deep Album"

    assert client.get("/api/source/catalog").json()["albums"][0]["state"] == "inbox"

    assert client.post("/api/purchases/state", json={"paths": [rel], "state": "deferred"}).status_code == 200
    assert client.get("/api/source/catalog").json()["albums"][0]["state"] == "deferred"

    assert client.post("/api/purchases/state", json={"paths": [rel], "state": "ignored"}).status_code == 200
    assert client.get("/api/source/catalog").json()["albums"][0]["state"] == "ignored"

    assert client.post("/api/purchases/state", json={"paths": [rel], "state": "inbox"}).status_code == 200
    assert client.get("/api/source/catalog").json()["albums"][0]["state"] == "inbox"
