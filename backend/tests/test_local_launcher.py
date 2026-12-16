import os
from pathlib import Path

import pytest

from flacflow import __main__ as launcher


@pytest.mark.parametrize("args", [[], ["--force"]])
def test_sample_generator_protects_unowned_purchases(tmp_path, args):
    import subprocess
    import sys

    source = tmp_path / "Acquisti"
    source.mkdir()
    original = source / "purchase.flac"
    original.write_bytes(b"precious")
    script = Path(__file__).resolve().parents[2] / "scripts" / "make_samples.py"
    run = subprocess.run([sys.executable, str(script), "--dest", str(tmp_path), *args],
                         capture_output=True, text=True, timeout=30)
    assert run.returncode != 0 and "Acquisti" in run.stderr
    assert original.read_bytes() == b"precious"


def test_local_paths_ignore_container_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("FLACFLOW_EXPORT_ROOTS", "/export")
    monkeypatch.setenv("FLACFLOW_STAGING", "/somewhere-else")
    monkeypatch.setenv("FLACFLOW_ALLOWED_HOSTS", "*")
    args = launcher.parser().parse_args(["--export", str(tmp_path / "Music, sorted")])
    settings = launcher.local_settings(args, tmp_path, tmp_path / "static")
    assert settings.allowed_roots == [tmp_path / "Music, sorted"]
    assert settings.staging_dir == tmp_path / "config/staging"
    assert settings.allowed_host_list == ["127.0.0.1"]
    assert settings.archive_root_paths == settings.reference_root_paths == []


def test_rejects_overlapping_or_missing_source_before_writing(tmp_path):
    args = launcher.parser().parse_args(["--source", str(tmp_path)])
    with pytest.raises(ValueError, match="overlaps"):
        launcher.local_settings(args, tmp_path, tmp_path)
    args.source = tmp_path / "missing"
    with pytest.raises(ValueError, match="does not exist"):
        launcher.local_settings(args, tmp_path, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_missing_audio_tool(tmp_path, monkeypatch):
    (tmp_path / "index.html").touch()
    monkeypatch.setenv("FLACFLOW_STATIC", str(tmp_path))
    monkeypatch.setattr(launcher.shutil, "which", lambda tool: None if tool == "ffprobe" else tool)
    with pytest.raises(ValueError, match="ffprobe"):
        launcher.preflight()


def test_native_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    assert launcher.data_home() == tmp_path / "Library/Application Support/FlacFlow"
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", "relative")
    assert launcher.data_home() == tmp_path / ".local/share/flacflow"
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert launcher.data_home() == tmp_path / "Local/FlacFlow"


def test_local_server_serves_browser_and_api(tmp_path, monkeypatch):
    import http.client
    import json
    import re
    import signal
    import subprocess
    import sys

    (tmp_path / "index.html").write_text("FlacFlow browser test")
    source = tmp_path / "purchases"
    source.mkdir()
    card = tmp_path / "SD music"
    card.mkdir()
    config = tmp_path / ("state 100%" if os.name == "nt" else "state 100%?")
    monkeypatch.setenv("FLACFLOW_STATIC", str(tmp_path))
    proc = subprocess.Popen(
        [sys.executable, "-m", "flacflow", "--source", str(source), "--export", str(tmp_path / "out"),
         "--extra-export-root", str(card), "--config", str(config), "--no-browser", "--port", "0"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=os.environ.copy(),
    )
    try:
        log = []
        for line in proc.stdout:
            log.append(line)
            if match := re.search(r"Open http://127\.0\.0\.1:(\d+)", line):
                break
        else:
            pytest.fail("".join(log))
        conn = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=5)
        try:
            for path, content in (("/", b"FlacFlow browser test"), ("/api/health", b"ok")):
                conn.request("GET", path)
                response = conn.getresponse()
                assert response.status == 200 and content in response.read()
            conn.request("GET", "/tools/folder-check")
            redirect = conn.getresponse()
            assert redirect.status == 307
            assert redirect.getheader("Location") == "../#/tools/folder-check"
            redirect.read()
            conn.request("GET", "/api/config")
            roots = json.loads(conn.getresponse().read())["export_roots"]
            assert [Path(root["path"]) for root in roots] == [(tmp_path / "out").resolve(), card.resolve()]
            assert all(root["writable"] for root in roots)
            assert not list(card.iterdir())
        finally:
            conn.close()
        assert (config / "flacflow.db").is_file()
        assert not list(source.iterdir())
    finally:
        if os.name == "nt":
            proc.terminate()
        else:
            proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=15)
        finally:
            proc.kill()
            proc.wait()


@pytest.mark.parametrize("flag", ["--config", "--source", "--export", "--extra-export-root"])
def test_demo_rejects_user_paths(flag, tmp_path):
    with pytest.raises(SystemExit) as exc:
        launcher.main(["--demo", flag, str(tmp_path)])
    assert exc.value.code == 2
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="Windows terminate() bypasses graceful shutdown")
def test_demo_generates_samples_and_cleans_up_on_sigterm(tmp_path, monkeypatch):
    import signal
    import subprocess
    import sys

    (tmp_path / "index.html").touch()
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("FLACFLOW_STATIC", str(tmp_path))
    user_folder = tmp_path / "real data"
    user_folder.mkdir()
    for key in ("CONFIG", "SOURCE", "STAGING", "EXPORT_ROOTS", "ARCHIVE_ROOTS"):
        monkeypatch.setenv(f"FLACFLOW_{key}", str(user_folder))
    monkeypatch.setenv("MAX_ENCODERS", "invalid container setting")
    proc = subprocess.Popen([sys.executable, "-m", "flacflow", "--demo", "--port", "0", "--no-browser"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        log = []
        for line in proc.stdout:
            log.append(line)
            if line.startswith("Open http://127.0.0.1:"):
                break
        else:
            pytest.fail("".join(log))
        base, = tmp_path.glob("flacflow-demo-*")
        assert (base / "config/flacflow.db").is_file()
        assert (base / "export").is_dir()
        assert list((base / "source/Acquisti").rglob("*.flac"))
        assert list((base / "source/Acquisti").rglob("*.mp3"))
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=15)
        assert not base.exists()
        assert list(user_folder.iterdir()) == []
    finally:
        proc.kill()
        proc.wait()


def test_demo_removes_generated_files_on_return(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("FLACFLOW_STATIC", str(tmp_path))
    (tmp_path / "index.html").touch()
    generated = []

    def inspect_library(settings, port, open_browser):
        generated.append(settings.source)
        assert list(settings.source.rglob("*.flac"))
        assert settings.config.parent == settings.source.parent == settings.allowed_roots[0].parent

    monkeypatch.setattr(launcher, "serve", inspect_library)
    assert launcher.main(["--demo", "--no-browser"]) == 0
    assert len(generated) == 1 and not generated[0].parent.exists()


def test_lock_rejects_second_launcher(tmp_path):
    path = tmp_path / ".launcher.lock"
    with path.open("ab") as first, path.open("ab") as second:
        launcher.lock_config(first)
        with pytest.raises((BlockingIOError, PermissionError)):
            launcher.lock_config(second)
    with path.open("ab") as next_launch:
        launcher.lock_config(next_launch)


def test_extra_folder_is_optional_and_bound_to_the_original_directory(tmp_path):
    card = tmp_path / "Lettore, città"
    card.mkdir()
    args = launcher.parser().parse_args(["--extra-export-root", str(card)])
    base = tmp_path / "home"
    settings = launcher.local_settings(args, base, tmp_path)
    assert settings.allowed_roots == [base / "export", card]
    assert settings.default_base("mp3") == base / "export" / "mp3"
    card.rename(tmp_path / "disconnected")
    assert settings.allowed_roots == [base / "export"]
    card.mkdir()
    assert settings.allowed_roots == [base / "export"]


def test_extra_folder_must_exist_and_be_separate(tmp_path):
    missing = tmp_path / "missing"
    args = launcher.parser().parse_args(["--extra-export-root", str(missing)])
    with pytest.raises(ValueError, match="existing folder"):
        launcher.local_settings(args, tmp_path, tmp_path)
    assert not missing.exists()
    for name in ("source", "export", "config"):
        folder = tmp_path / name / "Music"
        folder.mkdir(parents=True)
        args.extra_export_root = folder
        with pytest.raises(ValueError, match="overlaps"):
            launcher.local_settings(args, tmp_path, tmp_path)


def test_window_option_requires_helper_before_demo(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "REPO", tmp_path)
    monkeypatch.delenv("FLACFLOW_WINDOW_HELPER", raising=False)
    monkeypatch.setenv("FLACFLOW_STATIC", str(tmp_path))
    (tmp_path / "index.html").touch()
    with pytest.raises(SystemExit) as exc:
        launcher.main(["--window", "--demo"])
    assert exc.value.code == 1
    assert "standalone archive" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [tmp_path / "index.html"]
    with pytest.raises(SystemExit) as exc:
        launcher.parser().parse_args(["--no-browser", "--window"])
    assert exc.value.code == 2


def test_default_port_and_window_helper_override(tmp_path, monkeypatch):
    assert launcher.parser().parse_args([]).port == 8441
    monkeypatch.setattr(launcher, "REPO", tmp_path)
    monkeypatch.setenv("FLACFLOW_WINDOW_HELPER", "")
    assert launcher.window_helper().parent == tmp_path / "desktop"
    custom = tmp_path / "custom-helper"
    monkeypatch.setenv("FLACFLOW_WINDOW_HELPER", str(custom))
    assert launcher.window_helper() == custom.resolve()


def test_optional_native_roots_are_tied_to_original_directories(tmp_path):
    archive = tmp_path / "Old purchases"
    reference = tmp_path / "Comparison"
    archive.mkdir()
    reference.mkdir()
    args = launcher.parser().parse_args(["--archive", str(archive), "--reference", str(reference)])
    settings = launcher.local_settings(args, tmp_path, tmp_path)
    assert settings.archive_root_paths == [archive]
    assert settings.reference_root_paths == [reference]
    archive.rename(tmp_path / "Detached")
    archive.mkdir()
    assert settings.archive_root_paths == []
