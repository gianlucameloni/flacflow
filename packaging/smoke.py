"""Exercise the same archive users download, outside the source checkout."""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen


def export_sample(origin):
    def api(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(origin + "/api/" + path, data, {"Content-Type": "application/json", "X-FlacFlow": "1"})
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read() or b"null")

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
with tempfile.TemporaryDirectory(prefix="Music test ") as directory:
    with zipfile.ZipFile("flacflow.zip") as archive:
        archive.extractall(directory)
    app = Path(directory) / "FlacFlow"
    command = ["cmd", "/c", "flacflow.cmd"] if windows else ["sh", "flacflow.sh"]
    start = time.monotonic()
    proc = subprocess.Popen(
        [*command, "--demo", "--port", "0", "--no-browser"], cwd=app,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        errors="replace", start_new_session=not windows,
        env={**os.environ, "TEMP": directory, "TMP": directory, "TMPDIR": directory},
    )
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
