from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

from conftest import jpeg_bytes, wait_loaded
from sqlmodel import Session, select

from flacflow.db.models import SourceAlbumCache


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


def test_mixed_aac_and_external_artwork(client, settings, make_flac):
    from flacflow.core import source_catalog

    track = make_flac(settings.source / "Mixed/01.flac")
    aac = track.with_name("02.m4a")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(track), "-c:a", "aac", str(aac)], check=True)
    art = settings.config / "external.jpg"
    art.write_bytes(jpeg_bytes())
    track.with_name("cover.jpg").symlink_to(art)
    alac = track.with_name("03.m4a")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(track), "-c:a", "alac", str(alac)], check=True)
    assert source_catalog._album_kind("lossless", [track, alac]) == "lossless"
    assert source_catalog._album_kind("lossy", [aac, alac]) == "mixed"
    for _ in range(2):
        album = client.get("/api/source/catalog").json()["albums"][0]
        assert album["source_kind"] == "mixed"
        assert album["cover_rel"] is None
        assert not album["hi_res"]


def test_directory_cache_and_standalone_beyond_old_limit(client, settings, make_flac, monkeypatch):
    from flacflow.core import source_catalog

    root = settings.source.resolve()
    rip = root / "Rip"
    image = make_flac(rip / "image.flac")
    (rip / "rip.cue").write_text('FILE "image.flac" WAVE\n TRACK 01 AUDIO\n INDEX 01 00:00:00\n')
    with zipfile.ZipFile(rip / "z.zip", "w") as archive:
        archive.write(image, "01.flac")
    original = source_catalog._listdir
    calls = []

    def listing(folder):
        calls.append(folder)
        dirs, files = original(folder)
        if folder == root:
            files = [root / "unrelated.txt"] * 50000 + files
        return dirs, files

    monkeypatch.setattr(source_catalog, "_listdir", listing)
    url = "/api/source/catalog"
    for _ in range(2):
        data = client.get(url).json()
        assert {item["kind"] for item in data["standalone"]} == {"zip", "cue"}
        assert not data["albums"]
    assert calls == [root, rip]
    calls.clear()
    make_flac(rip / "More/01.flac")
    assert client.get(url).json()["albums"][0]["path"] == "Rip/More"
    assert root not in calls
    assert client.get(url + "?refresh=true").is_success
    assert root in calls


def test_concurrent_cold_catalog_shares_inventory(client, settings, make_flac, monkeypatch):
    from concurrent.futures import Future, ThreadPoolExecutor
    from threading import Event

    from flacflow.core import source_catalog

    make_flac(settings.source / "Album/01.flac")
    started, joined = Event(), Event()
    read = source_catalog._read_sample_header

    class ObservedFuture(Future):
        def result(self, *args, **kwargs):
            joined.set()
            return super().result(*args, **kwargs)

    def slow_header(path):
        started.set()
        assert joined.wait(5)
        return read(path)

    monkeypatch.setattr(source_catalog, "Future", ObservedFuture)
    monkeypatch.setattr(source_catalog, "_read_sample_header", slow_header)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(client.get, "/api/source/catalog")
        assert started.wait(5)
        second = pool.submit(client.get, "/api/source/catalog")
        assert first.result().json()["albums"] == second.result().json()["albums"]
    with Session(client.app.state.engine) as session:
        assert len(session.exec(select(SourceAlbumCache)).all()) == 1


def test_incremental_picker_and_persistent_preview(client, settings, make_flac, monkeypatch):
    from flacflow.core import source_catalog

    path = settings.source / "A/01.flac"
    make_flac(path, tags=[("ALBUM", "Original")])
    url = "/api/source/catalog"
    quick = url + "?incremental=true"
    initial = client.get(quick).json()["albums"]
    assert initial[0]["album"] == "Original"
    # A new app can render the previous result before touching any audio.
    client.app.state.source_catalog = source_catalog.SourceCatalog()
    assert client.get(url + "?preview=true").json()["albums"] == initial
    assert client.get(quick).json()["albums"] == initial
    checks = []
    stats = source_catalog._album_stats

    def counted(album, root):
        checks.append(album.folder.name)
        return stats(album, root)

    monkeypatch.setattr(source_catalog, "_album_stats", counted)
    assert client.get(quick).json()["albums"] == initial
    assert not checks
    make_flac(settings.source / "B/01.flac")
    assert len(client.get(quick).json()["albums"]) == 2
    assert checks == ["B"]
    make_flac(path, tags=[("ALBUM", "Updated")])
    client.app.state.source_catalog._verified -= 901
    assert client.get(quick).json()["albums"][0]["album"] == "Updated"
    path.unlink()
    assert [a["path"] for a in client.get(quick).json()["albums"]] == ["B"]
    checks.clear()
    client.get(url + "?refresh=true").raise_for_status()
    assert checks == ["B"]


def test_preview_does_not_wait_for_cold_scan(client, settings, make_flac, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from flacflow.core import source_catalog

    for folder in ("A", "B"):
        make_flac(settings.source / folder / "01.flac")
    started, release = Event(), Event()
    read = source_catalog._read_sample_header

    def pause(path):
        if path.parent.name == "B":
            started.set()
            assert release.wait(5)
        return read(path)

    monkeypatch.setattr(source_catalog, "_read_sample_header", pause)
    with ThreadPoolExecutor(1) as pool:
        scan = pool.submit(client.get, "/api/source/catalog?incremental=true")
        try:
            assert started.wait(5)
            preview = client.get("/api/source/catalog?preview=true").json()
            assert [a["path"] for a in preview["albums"]] == ["A"]
        finally:
            release.set()
        assert len(scan.result().json()["albums"]) == 2
