"""Run via stdin in an ephemeral release image, using its runtime user and dependencies."""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

root = Path("/tmp/smoke")
source = root / "source"
album = source / "Smoke"
album.mkdir(parents=True)
for extension, codec in (("wav", "pcm_s16le"), ("m4a", "alac")):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=d=1",
                    "-c:a", codec, str(album / f"{codec}.{extension}")], check=True)

env = {**os.environ, "FLACFLOW_SOURCE": str(source), "FLACFLOW_EXPORT_FLAC": str(root / "flac"),
       "FLACFLOW_EXPORT_MP3": str(root / "mp3")}
url = "http://127.0.0.1:8080/api/workspace"
with subprocess.Popen([sys.executable, "-m", "uvicorn", "flacflow.main:app", "--port", "8080"], env=env) as server:
    try:
        for _ in range(120):
            try:
                with urllib.request.urlopen(url, timeout=2):
                    break
            except urllib.error.URLError:
                if server.poll() is not None:
                    raise
                time.sleep(0.25)
        req = urllib.request.Request(url + "/open", data=b'{"path":"Smoke"}',
                                     headers={"Content-Type": "application/json", "X-FlacFlow": "1"})
        with urllib.request.urlopen(req, timeout=5):
            pass
        for _ in range(120):
            with urllib.request.urlopen(url, timeout=5) as response:
                result = json.load(response)
            if result["status"] != "loading":
                break
            time.sleep(0.25)
        if result["status"] != "loaded" or result["track_count"] != 2 or result["album_count"] != 1:
            raise RuntimeError(result)
    finally:
        server.terminate()
