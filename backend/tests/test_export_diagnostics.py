import errno
import os
from pathlib import Path

import pytest
from conftest import hash_tree
from test_export import open_ws, plan, run_export

from flacflow.core.export import diagnostics, flac_writer, mp3_encoder, publication, verify


def test_container_mount_and_start_time(monkeypatch):
    mountinfo = (
        "10 1 0:1 / / rw - overlay overlay rw\n"
        "11 1 0:2 / /export/My\\040Music rw - fuse.shfs shfs rw\n"
        "12 1 0:3 / /export rw - zfs pool/music rw\n"
    )
    files = {"mountinfo": mountinfo, "uptime": "120.5 500.0"}
    monkeypatch.setattr(Path, "read_text", lambda self, **kwargs: files[self.name])
    monkeypatch.setattr(Path, "read_bytes", lambda self: b"1 (app ) name) S " + b"0 " * 18 + b"10000 0")
    monkeypatch.setattr(diagnostics.os, "sysconf", lambda name: 100)
    assert diagnostics._filesystem(Path("/export/My Music/new/track")) == "fuse.shfs"
    assert diagnostics._filesystem(Path("/export/My Music2/track")) == "zfs"
    assert diagnostics._pid1_age() == "20.5"


@pytest.mark.parametrize(("destination", "module", "operation", "phase"), [
    ("flac", flac_writer, "rewrite_metadata", "metadata"),
    ("mp3", mp3_encoder, "encode_mp3", "encode"),
    ("flac", publication, "_publish", "publish"),
    ("mp3", verify, "MP3", "verify"),
])
def test_export_einval_diagnostic(client, library, settings, monkeypatch, caplog,
                                  destination, module, operation, phase):
    open_ws(client)
    preview = plan(client, (destination,))
    album = next(i["album_id"] for i in preview["items"] if i["path"].startswith("Rina/"))
    preview = plan(client, (destination,), album_ids=[album])

    def fail(*args, **kwargs):
        raise OSError(errno.EINVAL, "Invalid argument", "/private/artist/track")

    monkeypatch.setattr(module, operation, fail)
    result = run_export(client, preview)
    key = "verify_failed" if phase == "verify" else "error"
    assert result["totals"][key] == 1
    logs = [r.getMessage() for r in caplog.records if "Export EINVAL" in r.getMessage()]
    assert len(logs) == 1
    message = logs[0]
    assert f"run={result['id']} item=" in message
    assert f"destination={destination} phase={phase} filesystem=" in message
    assert f"active_writes={int(phase != 'verify')} pid1_age_s=" in message
    assert "traceback=" in message and ":fail" in message
    assert "Rina" not in message and "/private/" not in message
    assert str(settings.source) not in message
    assert "Invalid argument" in result["errors"][0]["message"]


def test_wrapped_error_counts_overlapping_writes_without_proc(monkeypatch, caplog):
    def unavailable(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(Path, "read_text", unavailable)
    writers = diagnostics.Writers()
    other = diagnostics.Operation(1, 1, "mp3", Path("/export/mp3"), writers)
    failed = diagnostics.Operation(1, 2, "flac", Path("/export/flac"), writers)
    token = diagnostics.current.set(failed)
    try:
        try:
            with other.writing("encode"), failed.writing("copy"):
                try:
                    raise OSError(errno.EINVAL, "private")
                except OSError as exc:
                    raise RuntimeError("private") from exc
        except RuntimeError as exc:
            diagnostics.report(exc)
        diagnostics.report(PermissionError(errno.EACCES, "private"))
    finally:
        diagnostics.current.reset(token)
    assert not writers.active
    assert len(caplog.records) == 1
    assert "phase=copy filesystem=unknown active_writes=2 pid1_age_s=unknown" in caplog.text
    assert "private" not in caplog.text


@pytest.mark.parametrize(("destination", "failures"), [("flac", 1), ("mp3", 1), ("flac", 3), ("flac", 4)])
def test_export_retries_artist_mkdir(client, library, settings, monkeypatch, caplog, destination, failures):
    before = hash_tree(settings.source)
    open_ws(client)
    preview = plan(client, (destination,))
    album = next(i["album_id"] for i in preview["items"] if i["path"].startswith("Rina/"))
    preview = plan(client, (destination,), album_ids=[album])
    base = settings.default_base(destination)
    mkdir = os.mkdir
    attempts = []

    def fail_artist(path, *args, **kwargs):
        if Path(path) == base / "Rina":
            attempts.append(path)
            if len(attempts) <= failures:
                raise OSError(errno.EINVAL, "Invalid argument", str(path))
        return mkdir(path, *args, **kwargs)

    delays = []
    monkeypatch.setattr(publication, "sleep", delays.append)
    monkeypatch.setattr(os, "mkdir", fail_artist)
    result = run_export(client, preview)
    recovered = failures < 4
    assert result["totals"]["verified"] == int(recovered)
    assert result["totals"]["error"] == int(not recovered)
    assert delays == [0.1, 0.25, 0.5][:failures]
    assert len(attempts) == len(delays) + 1
    assert (base / preview["items"][0]["path"]).is_file() is recovered
    assert hash_tree(settings.source) == before
    logs = [r.getMessage() for r in caplog.records if "Export EINVAL" in r.getMessage()]
    assert len(logs) == 2
    assert "outcome=retrying" in logs[0] and "traceback=" in logs[0]
    if recovered:
        assert f"outcome=recovered retries={failures}" in logs[1]
    else:
        assert "outcome=failed" in logs[1]
        assert "Invalid argument" in result["errors"][0]["message"]
        assert result["can_retry_failed"]
    for line in logs:
        assert f"run={result['id']} item=" in line
        assert f"destination={destination} phase=mkdir" in line
        assert "Rina" not in line and str(base) not in line


@pytest.mark.parametrize("scenario", ["concurrent", "cancel", "permission", "redirect"])
def test_mkdir_retry_boundaries(tmp_path, monkeypatch, caplog, scenario):
    dest = tmp_path.resolve() / "album" / "cover.jpg"
    op = diagnostics.Operation(1, 2, "flac", dest, diagnostics.Writers(), phase="cover")
    original = os.mkdir
    calls = []

    def mkdir(path, *args, **kwargs):
        calls.append(path)
        if scenario == "permission":
            raise PermissionError(errno.EACCES, "denied")
        if len(calls) == 1:
            raise OSError(errno.EINVAL, "Invalid argument")
        return original(path, *args, **kwargs)

    def wait(delay):
        assert delay == 0.1
        if scenario == "concurrent":
            original(dest.parent)
        elif scenario == "redirect":
            dest.parent.symlink_to(tmp_path, target_is_directory=True)

    def check_cancel():
        if scenario == "cancel":
            raise flac_writer.Cancelled

    monkeypatch.setattr(os, "mkdir", mkdir)
    monkeypatch.setattr(publication, "sleep", wait)
    token = diagnostics.current.set(op)
    try:
        if scenario == "concurrent":
            publication.ensure_export_parent(dest, check_cancel)
            assert dest.parent.is_dir() and op.phase == "cover"
            assert "outcome=recovered" in caplog.text
        else:
            errors = {"cancel": flac_writer.Cancelled, "permission": PermissionError, "redirect": OSError}
            with pytest.raises(errors[scenario]):
                publication.ensure_export_parent(dest, check_cancel)
            assert len(calls) == 1
            assert "outcome=recovered" not in caplog.text
            if scenario == "permission":
                assert "Export EINVAL" not in caplog.text
    finally:
        diagnostics.current.reset(token)
