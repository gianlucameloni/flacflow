"""Close a real GTK window under Xvfb and check its server and temporary library."""
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse


def run(bundle, work):
    subprocess.run(["unzip", "-q", bundle, "-d", work], check=True)
    log = work / "window.log"
    with log.open("w") as stream:
        process = subprocess.Popen([work / "FlacFlow/flacflow.sh", "--window", "--demo", "--port", "0"],
                                   stdout=stream, stderr=subprocess.STDOUT)
        try:
            for _ in range(300):
                text = log.read_text()
                if process.poll() is not None:
                    sys.exit(text)
                window = subprocess.check_output(["wmctrl", "-l"], text=True)
                match = re.search(r"^(0x\S+)\s+.* FlacFlow$", window, re.MULTILINE)
                if match and re.search(r'GET /assets/.*\.js HTTP/[^"]+" 200', text):
                    break
                time.sleep(0.2)
            else:
                sys.exit(f"The native window did not load the frontend.\n{text}")
            demo = Path(re.search(r"Creating a disposable demo library in (.+)", text)[1])
            port = urlparse(re.search(r"Desktop window at (http://127[.]0[.]0[.]1:\d+)", text)[1]).port
            subprocess.run(["wmctrl", "-ic", match[1]], check=True)
            if process.wait(timeout=20) or demo.exists():
                sys.exit(f"Closing the window left the demo running.\n{log.read_text()}")
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    sys.exit("The loopback server survived its window.")
            print("WebKit loaded the frontend. Closing its window stopped the server and removed the demo.")
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=20)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="FlacFlow window ") as work:
        run(Path(sys.argv[1]).resolve(), Path(work))
