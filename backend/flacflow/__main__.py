"""Start the local browser interface with ``python -m flacflow``."""

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import webbrowser
from itertools import combinations
from pathlib import Path

HOST = "127.0.0.1"
REPO = Path(__file__).resolve().parents[2]


def data_home() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "FlacFlow"
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        return (local if local.is_absolute() else Path.home() / "AppData" / "Local") / "FlacFlow"
    xdg = Path(os.environ.get("XDG_DATA_HOME", ""))
    return (xdg if xdg.is_absolute() else Path.home() / ".local" / "share") / "flacflow"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="flacflow", description="Run FlacFlow in your local browser.")
    p.add_argument("--source", type=Path, help="existing folder containing your purchases")
    p.add_argument("--export", type=Path, help="folder for exported libraries")
    p.add_argument("--config", type=Path, help="folder for the database, settings and cache")
    p.add_argument("--demo", action="store_true", help="try synthetic purchases in a disposable library")
    p.add_argument("--port", type=int, default=8080, help="local HTTP port (default: 8080)")
    p.add_argument("--no-browser", action="store_true", help="print the URL without opening a browser")
    p.add_argument("--version", action="version", version="FlacFlow " + os.getenv("FLACFLOW_VERSION", "0.0.0-dev"))
    return p


def preflight() -> Path:
    static = Path(os.getenv("FLACFLOW_STATIC", REPO / "frontend" / "dist")).expanduser().resolve()
    if not (static / "index.html").is_file():
        raise ValueError(f"Missing frontend at {static}. Run npm ci and npm run build in frontend/, or set FLACFLOW_STATIC.")
    missing = [tool for tool in ("ffmpeg", "ffprobe", "flac", "lame") if not shutil.which(tool)]
    if missing:
        raise ValueError(f"Install the missing audio tools and add them to PATH: {', '.join(missing)}")
    return static


def local_settings(args: argparse.Namespace, base: Path, static: Path):
    from .settings import LocalSettings

    source = (args.source or base / "source").expanduser().resolve()
    export = (args.export or base / "export").expanduser().resolve()
    config = (args.config or base / "config").expanduser().resolve()
    for first, second in combinations((source, export, config), 2):
        if first.is_relative_to(second) or second.is_relative_to(first):
            raise ValueError(f"Source, export and config folders must be separate: {first} overlaps {second}")
    if args.source and not source.is_dir():
        raise ValueError(f"Source folder does not exist: {source}")
    return LocalSettings(source=source, export_flac=export / "flac", export_mp3=export / "mp3",
                         config=config, static_dir=static, allowed_hosts=HOST,
                         version=os.getenv("FLACFLOW_VERSION", "0.0.0-dev"))


def lock_config(lock) -> None:
    """Hold the OS lock until the caller closes the file, including after a crash."""
    if os.name == "nt":
        import msvcrt

        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def serve(settings, port: int, open_browser: bool) -> None:
    import uvicorn

    from .main import create_app

    with socket.socket() as sock:
        option = socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR
        sock.setsockopt(socket.SOL_SOCKET, option, 1)
        sock.bind((HOST, port))
        sock.listen()
        url = f"http://{HOST}:{sock.getsockname()[1]}"

        class BrowserServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print(f"Open {url} in your browser. Press Ctrl+C here to stop.", flush=True)
                    if open_browser:
                        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

        settings.config.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (settings.config / ".launcher.lock").open("ab") as lock:
            try:
                lock_config(lock)
            except (BlockingIOError, PermissionError) as exc:
                raise ValueError(f"Another FlacFlow process is using {settings.config}") from exc
            settings.source.mkdir(parents=True, exist_ok=True)
            server = BrowserServer(uvicorn.Config(create_app(settings), host=HOST, port=port,
                                                  proxy_headers=False, timeout_graceful_shutdown=5))
            server.run(sockets=[sock])


def run_demo(args: argparse.Namespace, static: Path) -> None:
    script = Path(os.getenv("FLACFLOW_SAMPLE_SCRIPT", REPO / "scripts" / "make_samples.py")).resolve()
    if not script.is_file():
        raise ValueError(f"Missing sample generator: {script}. Set FLACFLOW_SAMPLE_SCRIPT to make_samples.py.")

    def terminate(signum, frame):
        # Uvicorn replays SIGTERM after shutdown. Unwind the temporary directory context too.
        raise SystemExit(128 + signum)

    signals = [signal.SIGTERM]
    if os.name == "nt":
        signals.append(signal.SIGBREAK)
    previous = {sig: signal.signal(sig, terminate) for sig in signals}
    try:
        with tempfile.TemporaryDirectory(prefix="flacflow-demo-") as temp:
            base = Path(temp).resolve()
            settings = local_settings(args, base, static)
            print(f"Creating a disposable demo library in {base}", flush=True)
            subprocess.run([sys.executable, str(script), "--dest", str(settings.source)],
                           env={**os.environ, "TMPDIR": str(base)}, check=True)
            serve(settings, args.port, not args.no_browser)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main(argv: list[str] | None = None) -> int:
    p = parser()
    args = p.parse_args(argv)
    if not 0 <= args.port <= 65535:
        p.error("--port must be between 0 and 65535")
    if args.demo and any((args.source, args.export, args.config)):
        p.error("--demo creates its own folders. Omit --source, --export and --config.")
    try:
        static = preflight()
        if args.demo:
            run_demo(args, static)
            return 0
        settings = local_settings(args, data_home(), static)
        serve(settings, args.port, not args.no_browser)
    except ModuleNotFoundError as exc:
        p.exit(1, f"Missing Python dependency {exc.name}. Run uv sync --frozen --project backend.\n")
    except subprocess.CalledProcessError as exc:
        p.exit(1, f"The sample generator exited with status {exc.returncode}.\n")
    except (OSError, ValueError) as exc:
        p.exit(1, f"FlacFlow: {exc}\n")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
