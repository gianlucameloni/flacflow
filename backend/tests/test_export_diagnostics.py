import errno
from pathlib import Path

import pytest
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
