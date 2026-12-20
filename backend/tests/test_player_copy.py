import errno
import os
import threading
import time

import pytest

from flacflow.core import player_copy


def _folders(settings):
    return {"source": str(settings.export_flac), "target": str(settings.export_mp3)}


def _preview(client, folders):
    result = client.post("/api/player-copy/preview", json=folders)
    assert result.status_code == 200, result.text
    return result.json()


def _start(client, folders, preview):
    result = client.post("/api/player-copy", json={**folders, "token": preview["token"]})
    assert result.status_code == 202, result.text


def _result(client):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        state = client.get("/api/player-copy", headers={"X-FlacFlow-Lang": "en"}).json(raw=True)
        if state["phase"] in ("done", "cancelled", "error"):
            return state
        time.sleep(0.01)
    pytest.fail("Player copy did not finish")


def test_preview_copy_and_repeat_preserve_existing_files(client, settings, make_flac):
    source, target = settings.export_flac, settings.export_mp3
    album = make_flac(source / "Artist" / "Album" / "Track.flac")
    present = make_flac(source / "Present.flac")
    make_flac(source / "Conflict.flac")
    make_flac(source / "Blocked" / "Track.flac")
    (source / "notes.txt").write_text("extra")
    (source / "unfinished.flac.part").write_bytes(b"unfinished")
    (target / "Present.flac").write_bytes(b"0" * present.stat().st_size)
    (target / "Conflict.flac").write_bytes(b"keep")
    (target / "Blocked").write_bytes(b"keep this too")
    (target / "Only on player.mp3").write_bytes(b"keep this too")

    folders = _folders(settings)
    plan = _preview(client, folders)
    assert plan["counts"] == {"missing": 1, "present": 1, "conflict": 2, "update": 0}
    assert plan["samples"]["missing"] == ["Artist/Album/Track.flac"]
    assert plan["bytes"] == album.stat().st_size
    assert plan["free"] > 0
    assert not (target / "Artist").exists()
    _start(client, folders, plan)
    assert _result(client)["phase"] == "done"
    assert (target / "Artist" / "Album" / "Track.flac").read_bytes() == album.read_bytes()
    assert (target / "Present.flac").read_bytes() == b"0" * present.stat().st_size
    assert (target / "Conflict.flac").read_bytes() == b"keep"
    assert (target / "Blocked").read_bytes() == b"keep this too"
    assert (target / "Only on player.mp3").read_bytes() == b"keep this too"
    assert not (target / "notes.txt").exists()
    assert _preview(client, folders)["counts"] == {"missing": 0, "present": 2, "conflict": 2, "update": 0}


def test_paths_links_and_mount_swap_are_refused(client, settings, make_flac):
    folders = _folders(settings)
    make_flac(settings.export_flac / "Track.flac")
    assert client.post("/api/player-copy/preview", json={**folders, "target": folders["source"]}).status_code == 400
    assert client.post("/api/player-copy/preview", json={**folders, "target": str(settings.source)}).status_code == 400

    target = settings.export_mp3
    path = target / "link"
    path.symlink_to(settings.export_flac, target_is_directory=True)
    listing = client.get("/api/export/folders", params={"path": str(target), "kind": "player"}).json()
    assert all(entry["name"] != "link" for entry in listing["entries"])
    assert client.post("/api/player-copy/preview", json={**folders, "target": str(path)}).status_code == 400
    path.unlink()

    plan = _preview(client, folders)
    target.rename(target.with_name("disconnected"))
    target.mkdir()
    _start(client, folders, plan)
    state = _result(client)
    assert state["error"]["code"] == "player_copy.stale"
    assert list(target.iterdir()) == []


def test_after_preview_arrival_and_copy_cancellation(client, settings, make_flac, monkeypatch):
    make_flac(settings.export_flac / "Track.flac")
    folders = _folders(settings)
    root = settings.export_mp3
    real_publish = player_copy.publish_new

    def concurrent_arrival(temp, name, *, dir_fd=None):
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666, dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as existing:
            existing.write(b"arrived during transfer")
        real_publish(temp, name, dir_fd=dir_fd)

    monkeypatch.setattr(player_copy, "publish_new", concurrent_arrival)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["error"]["code"] == "player_copy.stale"
    existing = root / "Track.flac"
    assert existing.read_bytes() == b"arrived during transfer"
    assert not list(root.glob(".flacflow-player-*"))
    existing.unlink()

    ready, resume = threading.Event(), threading.Event()
    real_digest = player_copy._digest

    def delayed_digest(file, stop, output=None):
        if output is not None:
            ready.set()
            assert resume.wait(5)
        return real_digest(file, stop, output)

    monkeypatch.setattr(player_copy, "_digest", delayed_digest)
    _start(client, folders, _preview(client, folders))
    try:
        assert ready.wait(5)
        assert client.post("/api/player-copy/cancel").json() == {"cancelling": True}
    finally:
        resume.set()
    assert _result(client)["phase"] == "cancelled"
    assert list(root.iterdir()) == []


def test_insufficient_space_before_copy(client, settings, make_flac, monkeypatch):
    make_flac(settings.export_flac / "Track.flac")
    folders = _folders(settings)
    plan = _preview(client, folders)
    monkeypatch.setattr(player_copy.Directory, "free", lambda self: 0)
    _start(client, folders, plan)
    assert _result(client)["error"]["code"] == "player_copy.space"
    assert list(settings.export_mp3.iterdir()) == []


def test_unsupported_publication_removes_only_the_temporary_file(client, settings, make_flac, monkeypatch):
    make_flac(settings.export_flac / "Track.flac")
    copy_only = settings.export_mp3 / "Keep.flac"
    copy_only.write_bytes(b"keep")
    folders = _folders(settings)

    def unsupported(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "exclusive publication unavailable")

    monkeypatch.setattr(player_copy, "publish_new", unsupported)
    monkeypatch.setattr(player_copy, "DIRECT_COPY_FALLBACK", False)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["error"]["code"] == "player_copy.publish_unsupported"
    assert list(settings.export_mp3.iterdir()) == [copy_only]
    assert copy_only.read_bytes() == b"keep"


def test_publish_new_only_moves_player_temps_in_place(tmp_path):
    original = tmp_path / "Track.flac"
    original.write_bytes(b"keep")
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(OSError):
        player_copy.publish_new(original, tmp_path / "renamed.flac")
    temp = tmp_path / ".flacflow-player-test.part"
    temp.write_bytes(b"copy")
    with pytest.raises(OSError):
        player_copy.publish_new(temp, other / "Track.flac")
    assert original.read_bytes() == b"keep"
    assert temp.read_bytes() == b"copy"
    assert not list(other.iterdir())


def test_preview_identity_matches_open_file_after_edit(tmp_path):
    path = tmp_path / "Track.flac"
    path.write_bytes(b"first")
    path.write_bytes(b"changed")
    before = player_copy._fingerprint(path.stat(follow_symlinks=False))
    with path.open("rb") as track:
        assert player_copy._fingerprint(os.fstat(track.fileno())) == before


def test_album_and_playlist_selection_copies_the_union(client, settings, make_flac):
    source, target = settings.export_flac, settings.export_mp3
    for relative in ("Album A/First.flac", "Album A/Second.flac", "Album B/Chosen.flac", "Album B/Other.flac"):
        make_flac(source / relative)
    lists = source / "Lists"
    lists.mkdir()
    (lists / "Trip.m3u8").write_text(
        "#EXTM3U\n../Album A/First.flac\n../Album B/Chosen.flac\n../../private.flac\n"
        "https://example.test/stream.flac\nC:\\Outside.flac\n../Album B/Unknown.flac\n",
        encoding="utf-8-sig",
    )
    folders = _folders(settings)
    catalog = client.post("/api/player-copy/catalog", json=folders).json()
    assert catalog == {
        "albums": [{"path": "Album A", "tracks": 2}, {"path": "Album B", "tracks": 2}],
        "playlists": ["Lists/Trip.m3u8"],
    }
    selected = {**folders, "selection": {"albums": ["Album A"], "playlists": ["Lists/Trip.m3u8"]}}
    plan = _preview(client, selected)
    assert plan["counts"]["missing"] == 3
    assert plan["ignored_playlist_entries"] == 4
    _start(client, folders, plan)
    assert _result(client)["error"]["code"] == "player_copy.stale"
    assert list(target.iterdir()) == []

    _start(client, selected, plan)
    assert _result(client)["phase"] == "done"
    assert sorted(p.relative_to(target).as_posix() for p in target.rglob("*.flac")) == [
        "Album A/First.flac", "Album A/Second.flac", "Album B/Chosen.flac",
    ]
    assert not list(target.rglob("*.m3u8"))


def test_playlist_edits_invalidate_preview(client, settings, make_flac):
    source = settings.export_flac
    make_flac(source / "First.flac")
    make_flac(source / "Second.flac")
    playlist = source / "Selection.m3u8"
    playlist.write_text("First.flac\n")
    selected = {**_folders(settings), "selection": {"playlists": [playlist.name]}}
    plan = _preview(client, selected)
    playlist.write_text("Second.flac\n")
    _start(client, selected, plan)
    assert _result(client)["error"]["code"] == "player_copy.stale"
    assert list(settings.export_mp3.iterdir()) == []


def test_sync_requires_opt_in_and_verified_copy_history(client, settings, make_flac):
    source, target = settings.export_flac, settings.export_mp3
    tracked = make_flac(source / "Copied.flac")
    edited = make_flac(source / "Edited on player.flac")
    make_flac(source / "Untracked.flac", tags=[("TITLE", "New export")])
    untracked_target = target / "Untracked.flac"
    untracked_target.write_bytes(b"this copy predates the ledger")
    folders = _folders(settings)
    watched = {**folders, "update": True}
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"

    previous = tracked.read_bytes()
    make_flac(tracked, tags=[("TITLE", "Updated export")])
    make_flac(edited, tags=[("TITLE", "Edited export")])
    foreign = b"0" * (target / edited.name).stat().st_size
    (target / edited.name).write_bytes(foreign)
    assert _preview(client, folders)["counts"]["update"] == 0
    plan = _preview(client, watched)
    assert plan["samples"]["update"] == [tracked.name]
    assert set(plan["samples"]["conflict"]) == {edited.name, untracked_target.name}
    assert (target / tracked.name).read_bytes() == previous

    _start(client, watched, plan)
    assert _result(client)["phase"] == "done"
    assert (target / tracked.name).read_bytes() == tracked.read_bytes()
    assert (target / edited.name).read_bytes() == foreign
    assert untracked_target.read_bytes() == b"this copy predates the ledger"
    assert _preview(client, watched)["counts"]["update"] == 0


def test_sync_keeps_an_arrival_and_displaced_audio(client, settings, make_flac, monkeypatch):
    source, target = settings.export_flac, settings.export_mp3
    track = make_flac(source / "Track.flac")
    before = track.read_bytes()
    folders = _folders(settings)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"

    make_flac(track, tags=[("TITLE", "New export")])
    real_publish = player_copy.publish_new

    def arrival(tmp, name, *, dir_fd=None):
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666, dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as file:
            file.write(b"arrived during replacement")
        real_publish(tmp, name, dir_fd=dir_fd)

    monkeypatch.setattr(player_copy, "publish_new", arrival)
    watched = {**folders, "update": True}
    _start(client, watched, _preview(client, watched))
    assert _result(client)["error"]["code"] == "player_copy.backup_kept"
    assert (target / track.name).read_bytes() == b"arrived during replacement"
    backup, = list(target.glob("FlacFlow previous *.backup"))
    assert backup.read_bytes() == before


def test_sync_history_does_not_follow_the_mount_path_to_another_player(client, settings, make_flac):
    track = make_flac(settings.export_flac / "Track.flac")
    folders = _folders(settings)
    content = track.read_bytes()
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"
    target = settings.export_mp3
    target.rename(target.with_name("disconnected"))
    target.mkdir()
    (target / track.name).write_bytes(content)
    make_flac(track, tags=[("TITLE", "New export")])
    assert _preview(client, {**folders, "update": True})["counts"]["update"] == 0
    assert (target / track.name).read_bytes() == content


def _no_exclusive_rename(*args, **kwargs):
    raise OSError(errno.ENOTSUP, "exclusive rename unavailable")


def test_direct_copy_verifies_new_files_and_keeps_arrivals(client, settings, make_flac, monkeypatch):
    folder, target = settings.export_flac, settings.export_mp3
    first = make_flac(folder / "First.flac")
    folders = _folders(settings)
    monkeypatch.setattr(player_copy, "DIRECT_COPY_FALLBACK", True)
    monkeypatch.setattr(player_copy, "publish_new", _no_exclusive_rename)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"
    assert (target / first.name).read_bytes() == first.read_bytes()

    make_flac(folder / "Second.flac")

    def arrival(tmp, name, *, dir_fd=None):
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666, dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as file:
            file.write(b"arrived before the fallback")
        _no_exclusive_rename()

    monkeypatch.setattr(player_copy, "publish_new", arrival)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["error"]["code"] == "player_copy.stale"
    assert (target / "Second.flac").read_bytes() == b"arrived before the fallback"
    assert not list(target.glob("*flacflow-player-*.part"))


def test_bad_direct_copy_is_never_reported_as_verified(client, settings, make_flac, monkeypatch):
    track = make_flac(settings.export_flac / "Track.flac")
    target = settings.export_mp3 / track.name
    folders = _folders(settings)
    monkeypatch.setattr(player_copy, "DIRECT_COPY_FALLBACK", True)
    monkeypatch.setattr(player_copy, "publish_new", _no_exclusive_rename)
    digest = player_copy._digest

    def corrupt_direct_write(source, stop, output=None):
        result = digest(source, stop, output)
        if output is not None and target.exists() and os.fstat(output.fileno()).st_ino == target.stat().st_ino:
            output.write(b"unexpected extra bytes")
        return result

    monkeypatch.setattr(player_copy, "_digest", corrupt_direct_write)
    _start(client, folders, _preview(client, folders))
    state = _result(client)
    assert state["error"]["code"] == "player_copy.verify"
    assert state["done"] == 0
    assert list(target.parent.iterdir()) == []


def test_direct_copy_cancellation_removes_the_partial_file(client, settings, make_flac, monkeypatch):
    track = make_flac(settings.export_flac / "Track.flac")
    target = settings.export_mp3 / track.name
    folders = _folders(settings)
    monkeypatch.setattr(player_copy, "DIRECT_COPY_FALLBACK", True)
    monkeypatch.setattr(player_copy, "publish_new", _no_exclusive_rename)
    start, resume = threading.Event(), threading.Event()
    digest = player_copy._digest

    def delay_direct_write(source, stop, output=None):
        if output is not None and target.exists():
            output.write(b"partial")
            output.flush()
            start.set()
            assert resume.wait(5)
        return digest(source, stop, output)

    monkeypatch.setattr(player_copy, "_digest", delay_direct_write)
    _start(client, folders, _preview(client, folders))
    try:
        assert start.wait(5)
        assert client.post("/api/player-copy/cancel").json() == {"cancelling": True}
    finally:
        resume.set()
    assert _result(client)["phase"] == "cancelled"
    assert list(target.parent.iterdir()) == []


def test_direct_copy_fallback_does_not_replace_existing_files(client, settings, make_flac, monkeypatch):
    track = make_flac(settings.export_flac / "Track.flac")
    original = track.read_bytes()
    folders = _folders(settings)
    watched = {**folders, "update": True}
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"

    make_flac(track, tags=[("TITLE", "New export")])
    monkeypatch.setattr(player_copy, "DIRECT_COPY_FALLBACK", True)
    monkeypatch.setattr(player_copy, "move_player_backup", _no_exclusive_rename)
    _start(client, watched, _preview(client, watched))
    assert _result(client)["error"]["code"] == "player_copy.update_unsupported"
    player = settings.export_mp3
    assert (player / track.name).read_bytes() == original
    assert not list(player.glob("*flacflow-player-*.part"))
    assert not list(player.glob("FlacFlow previous *.backup"))


def test_recover_displaced_track_on_next_preview(client, settings, make_flac, monkeypatch):
    track = make_flac(settings.export_flac / "Track.flac")
    folders = _folders(settings)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"
    dest = settings.export_mp3 / track.name
    original = dest.read_bytes()
    make_flac(track, tags=[("TITLE", "After")])
    watched = {**folders, "update": True}
    move = player_copy.move_player_backup

    def interrupt(*args, **kwargs):
        move(*args, **kwargs)
        raise OSError("stopped after backup rename")

    with monkeypatch.context() as patch:
        patch.setattr(player_copy, "move_player_backup", interrupt)
        _start(client, watched, _preview(client, watched))
        assert _result(client)["phase"] == "error"
    assert not dest.exists()
    backup, = dest.parent.glob("FlacFlow previous *.backup")
    marker = dest.parent / player_copy.DEVICE_MARKER
    identity = marker.read_bytes()
    marker.write_bytes(b"0" * 32)
    assert _preview(client, watched)["counts"]["missing"] == 1
    assert not dest.exists()
    marker.write_bytes(identity)
    dest.write_bytes(b"other arrival")
    _preview(client, watched)
    assert dest.read_bytes() == b"other arrival"
    assert backup.read_bytes() == original
    dest.unlink()
    backup.write_bytes(b"externally changed")
    _preview(client, watched)
    assert not dest.exists()
    backup.write_bytes(original)
    plan = _preview(client, watched)
    assert plan["counts"]["update"] == 1
    assert dest.read_bytes() == original
    assert not backup.exists()
    _start(client, watched, plan)
    assert _result(client)["phase"] == "done"
    assert dest.read_bytes() == track.read_bytes()


def test_recover_only_recorded_inactive_partial(client, settings, make_flac):
    source = make_flac(settings.export_flac / "Album" / "Track.flac")
    target = settings.export_mp3
    album = target / "Album"
    album.mkdir()
    key = "a" * 32
    partial = album / f".flacflow-player-{key}.part"
    other = album / (".flacflow-player-" + "b" * 32 + ".part")
    prefix = source.read_bytes()[:64]
    partial.write_bytes(prefix)
    other.write_bytes(prefix)
    journal = settings.config / "player-transfers" / f"{key}.json"
    journal.parent.mkdir(exist_ok=True)
    fingerprint = player_copy._fingerprint
    pending = player_copy.PendingCopy(
        source=str(settings.export_flac), target=str(target), root=fingerprint(target.stat())[:2],
        parent=fingerprint(album.stat())[:2], device=None, parts=("Album", source.name),
        original=fingerprint(source.stat()), temporary=fingerprint(partial.stat())[:2],
        baseline=None, checksum=None,
    )
    folders = _folders(settings)
    with journal.open("xb") as active:
        player_copy.lock_config(active)
        active.write(pending.model_dump_json().encode())
        active.flush()
        _preview(client, folders)
        assert partial.exists()
    partial.write_bytes(b"changed")
    _preview(client, folders)
    assert partial.read_bytes() == b"changed"
    partial.write_bytes(prefix)
    _preview(client, folders)
    assert not partial.exists()
    assert not journal.exists()
    assert other.read_bytes() == prefix


def test_recover_published_update_before_history_commit(client, settings, make_flac, monkeypatch):
    track = make_flac(settings.export_flac / "Track.flac")
    folders = {**_folders(settings), "update": True}
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"
    make_flac(track, tags=[("TITLE", "After")])

    def interrupted(*args):
        raise OSError("history commit interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(player_copy.PlayerCopyManager, "_record", interrupted)
        _start(client, folders, _preview(client, folders))
        assert _result(client)["phase"] == "error"
    assert (settings.export_mp3 / track.name).read_bytes() == track.read_bytes()
    assert _preview(client, folders)["counts"]["present"] == 1
    make_flac(track, tags=[("TITLE", "Another update")])
    assert _preview(client, folders)["counts"]["update"] == 1


def test_exfat_checks_peak_space_in_copy_order(client, settings, monkeypatch):
    source = settings.export_flac
    target = settings.export_mp3
    folders = _folders(settings)
    for name, size in (("1.flac", 20), ("2.flac", 50), ("3.flac", 10)):
        (source / name).write_bytes(b"x" * size)
    monkeypatch.setattr(player_copy.Directory, "free", lambda self: 119)
    monkeypatch.setattr(player_copy, "_mac_filesystem", lambda directory: "")
    assert _preview(client, folders)["required_bytes"] == 80
    monkeypatch.setattr(player_copy, "_mac_filesystem", lambda directory: "exfat")
    preview = _preview(client, folders)
    assert preview["bytes"] == 80
    assert preview["required_bytes"] == 120  # 20 already copied, then two copies of 50
    _start(client, folders, preview)
    assert _result(client)["error"]["code"] == "player_copy.direct_space"
    assert not list(target.iterdir())
    monkeypatch.setattr(player_copy.Directory, "free", lambda self: 120)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"
    assert _preview(client, folders)["required_bytes"] == 0


@pytest.mark.parametrize("failure, code", [(errno.ENOSPC, "player_copy.space"), (errno.EACCES, "player_copy.io")])
def test_write_error_after_preview(client, settings, make_flac, monkeypatch, failure, code):
    track = make_flac(settings.export_flac / "Track.flac")
    folders = _folders(settings)
    digest = player_copy._digest

    def fail_write(source, stop, output=None):
        if output is not None:
            output.write(b"partial")
            raise OSError(failure, os.strerror(failure))
        return digest(source, stop, output)

    with monkeypatch.context() as patch:
        patch.setattr(player_copy, "_digest", fail_write)
        _start(client, folders, _preview(client, folders))
        assert _result(client)["error"]["code"] == code
    assert not list(settings.export_mp3.iterdir())
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"
    assert (settings.export_mp3 / track.name).read_bytes() == track.read_bytes()


@pytest.mark.skipif(os.name == "nt", reason="macOS FAT uses POSIX directory descriptors")
def test_fat_stage_rejects_replacement_before_reopen(client, settings, make_flac, monkeypatch):
    make_flac(settings.export_flac / "Track.flac")
    folders = _folders(settings)
    monkeypatch.setattr(player_copy, "_mac_filesystem", lambda directory: "msdos")
    real_open = player_copy.Directory.open

    def replace_before_open(directory, part, flags, mode=0o666):
        if part.endswith(".part") and not flags & os.O_CREAT:
            path = directory.path / part
            path.unlink()
            path.write_bytes(b"other file bytes")
        return real_open(directory, part, flags, mode)

    monkeypatch.setattr(player_copy.Directory, "open", replace_before_open)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["error"]["code"] == "player_copy.stale"
    foreign, = settings.export_mp3.iterdir()
    assert foreign.read_bytes() == b"other file bytes"


@pytest.mark.skipif(os.name == "nt", reason="macOS FAT uses POSIX directory descriptors")
def test_fat_stage_records_reopened_identity_and_preserves_short_files(client, settings, monkeypatch):
    track = settings.export_flac / "Track.flac"
    track.write_bytes(b"short")
    folders = _folders(settings)
    monkeypatch.setattr(player_copy, "_mac_filesystem", lambda directory: "msdos")
    digest = player_copy._digest

    def check_stage(source, stop, output=None):
        if output is not None:
            journal, = (settings.config / "player-transfers").glob("*.json")
            pending = player_copy.PendingCopy.model_validate_json(journal.read_bytes())
            assert os.fstat(output.fileno()).st_size > 0
            assert pending.temporary == player_copy._fingerprint(os.fstat(output.fileno()))[:2]
        return digest(source, stop, output)

    monkeypatch.setattr(player_copy, "_digest", check_stage)
    _start(client, folders, _preview(client, folders))
    assert _result(client)["phase"] == "done"
    assert (settings.export_mp3 / track.name).read_bytes() == b"short"
