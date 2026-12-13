"""Exercise the same archive users download, outside the source checkout."""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.request import urlopen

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
        for path, expected in (("/", b"FlacFlow"), ("/api/health", b"ok")):
            with urlopen(match[1] + path, timeout=10) as response:
                if expected not in response.read():
                    sys.exit(f"Unexpected response at {path}")
        print(f"Demo ready after {time.monotonic() - start:.1f}s")
    finally:
        if proc.poll() is None:
            if windows:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=True)
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=30)
