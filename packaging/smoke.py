"""Exercise the same archive users download, outside the source checkout."""
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def export_sample(origin):
    def api(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(origin + "/api/" + path, data, {"Content-Type": "application/json", "X-FlacFlow": "1"})
        try:
            with urlopen(request, timeout=30) as response:
                return json.loads(response.read() or b"null")
        except HTTPError as exc:
            sys.exit(f"{path} returned {exc.code}: {exc.read().decode(errors='replace')}")

    def wait(path, expected):
        for _ in range(60):
            state = api(path)
            if state["status"] == expected:
                return
            if state["status"] in {"error", "failed", "cancelled"}:
                break
            time.sleep(1)
        sys.exit(f"Expected {expected} at {path}, got {state}")

    api("workspace/open", {"path": "Acquisti/HDtracks"})
    wait("workspace", "loaded")
    albums = {"album_ids": [album["id"] for album in api("albums")]}
    if not albums["album_ids"]:
        sys.exit("Demo album missing")
    preview = api("pipeline/preview", albums)
    api("pipeline/apply", {**albums, "token": preview["token"]})
    profile = api("export-profiles")[0]
    options = {"profile_id": profile["id"], "destinations": ["flac", "mp3"], "album_ids": None}
    plan = api("export/plan", options)
    run = api("export/runs", {**options, "token": plan["token"], "conflict": None})
    wait(f"export/runs/{run['id']}", "done")
    for fmt in options["destinations"]:
        folder = Path(profile[fmt]["base_path"])
        if not any(folder.rglob("*." + fmt)):
            sys.exit(f"No {fmt} files in {folder}")
    print("Sample album exported to FLAC and MP3")

    source = Path(profile["flac"]["base_path"])
    player = source.parent / "Player Card"
    player.mkdir()
    folders = {"source": str(source), "target": str(player)}
    plan = api("player-copy/preview", folders)
    if plan["counts"]["missing"] == 0:
        sys.exit(f"No files to transfer: {plan}")
    api("player-copy", {**folders, "token": plan["token"]})
    for _ in range(60):
        transfer = api("player-copy")
        if transfer["phase"] not in ("checking", "copying"):
            break
        time.sleep(1)
    if transfer["phase"] != "done" or transfer["done"] != plan["counts"]["missing"]:
        sys.exit(f"Player copy failed: {transfer}")
    for original in source.rglob("*.flac"):
        if (player / original.relative_to(source)).read_bytes() != original.read_bytes():
            sys.exit(f"Player copy differs: {original}")
    print("Sample album copied to the player folder")


windows = sys.platform == "win32"
prefix = "Música 東京 test " if len(sys.argv) > 1 else "Música test "
with tempfile.TemporaryDirectory(prefix=prefix) as directory:
    package = Path(sys.argv[1] if len(sys.argv) > 1 else "flacflow.zip").resolve()
    appimage = package.suffix == ".AppImage"
    if appimage:
        # Hosted runners can lack /dev/fuse. Use the runtime's extract-and-run mode.
        cli = [str(package), "--appimage-extract-and-run"]
        launch = [*cli, "--demo", "--port", "0"]
    else:
        with zipfile.ZipFile(package) as archive:
            archive.extractall(directory)
            for name in ("FlacFlow.command", "FlacFlow.desktop", "flacflow.sh"):
                entry = archive.getinfo("FlacFlow/" + name)
                if entry.create_system != 3 or stat.S_IMODE(entry.external_attr >> 16) != 0o755:
                    sys.exit(f"Launcher lacks executable permissions in the ZIP: {name}")
            for entry in archive.infolist():
                if not windows and entry.external_attr >> 16 & 0o111:
                    (Path(directory) / entry.filename).chmod(entry.external_attr >> 16)
        app = Path(directory) / "FlacFlow"
        if windows:
            cli = ["cmd", "/d", "/c", "call", str(app / "flacflow.cmd")]
            launch = ["cmd", "/d", "/c", "call", str(app / "Open FlacFlow.cmd")]
        else:
            cli = [str(app / "flacflow.sh")]
            launch = [str(app / "FlacFlow.command")]
    # File managers can start the process outside the extracted folder.
    env = {**os.environ, "TEMP": directory, "TMP": directory, "TMPDIR": directory}
    if appimage or (app / "runtime").is_dir():
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32") if windows else "/usr/bin:/bin"
    help_text = subprocess.check_output([*cli, "--help"], cwd=directory, env=env, encoding="utf-8")
    if "--demo" not in help_text or "--source" not in help_text:
        sys.exit("Missing command-line launcher options")
    start = time.monotonic()
    proc = subprocess.Popen(
        [*launch, "--no-browser"], cwd=directory, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        errors="replace", start_new_session=not windows, env=env,
    )
    if not appimage:
        proc.stdin.write("D\n")
    proc.stdin.close()
    try:
        for line in proc.stdout:
            print(line, end="", flush=True)
            match = re.search(r"Open (http://127[.]0[.]0[.]1:\d+)", line)
            if match:
                break
        else:
            sys.exit("Launcher stopped before serving the demo")
        # Keep draining access logs while polling jobs on runners with small pipe buffers.
        threading.Thread(target=proc.stdout.read, daemon=True).start()
        for path, expected in (("/", b"FlacFlow"), ("/api/health", b"ok")):
            with urlopen(match[1] + path, timeout=10) as response:
                if expected not in response.read():
                    sys.exit(f"Unexpected response at {path}")
        print(f"Demo ready after {time.monotonic() - start:.1f}s")
        export_sample(match[1])
    finally:
        if proc.poll() is None:
            if windows:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=True)
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=30)
