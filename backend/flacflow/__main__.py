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

from .i18n import Msg, render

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
    p.add_argument("--extra-export-root", type=Path, metavar="DIR",
                   help="also allow exports and folder tools in this existing directory")
    p.add_argument("--archive", type=Path, help="existing root for archiving purchases")
    p.add_argument("--reference", type=Path, help="existing read-only comparison root")
    p.add_argument("--config", type=Path, help="folder for the database, settings and cache")
    p.add_argument("--demo", action="store_true", help="try synthetic purchases in a disposable library")
    p.add_argument("--port", type=int, default=8441, help="local HTTP port (default: 8441)")
    display = p.add_mutually_exclusive_group()
    display.add_argument("--no-browser", dest="display", action="store_const", const="headless",
                         help="print the URL without opening a browser")
    display.add_argument("--window", dest="display", action="store_const", const="window",
                         help="open a desktop window and stop the server when it closes")
    p.set_defaults(display="browser")
    p.add_argument("--version", action="version", version="FlacFlow " + os.getenv("FLACFLOW_VERSION", "0.0.0-dev"))
    return p


def launcher_error(message: Msg) -> ValueError:
    return ValueError(render(message, "en"))


def preflight() -> Path:
    static = Path(os.getenv("FLACFLOW_STATIC", REPO / "frontend" / "dist")).expanduser().resolve()
    if not (static / "index.html").is_file():
        raise launcher_error(Msg("launcher.missing_frontend", path=static))
    missing = [tool for tool in ("ffmpeg", "ffprobe", "flac", "lame") if not shutil.which(tool)]
    if missing:
        raise launcher_error(Msg("launcher.missing_tools", tools=", ".join(missing)))
    return static


def local_settings(args: argparse.Namespace, base: Path, static: Path):
    from .settings import LocalSettings

    source = (args.source or base / "source").expanduser().resolve()
    export = (args.export or base / "export").expanduser().resolve()
    config = (args.config or base / "config").expanduser().resolve()
    folders = [source, export, config]
    extra = None
    if args.extra_export_root is not None:
        folder = args.extra_export_root.expanduser().resolve()
        if not folder.is_dir():
            raise launcher_error(Msg("launcher.extra_directory", path=folder))
        stat = folder.stat()
        extra = (folder, stat.st_dev, stat.st_ino)
        folders.append(folder)
    optional = {}
    for key in ("archive", "reference"):
        if arg := getattr(args, key, None):
            folder = arg.expanduser().resolve()
            if not folder.is_dir():
                raise launcher_error(Msg("launcher.extra_directory", path=folder))
            stat = folder.stat()
            optional[key] = (folder, stat.st_dev, stat.st_ino)
            folders.append(folder)
    for first, second in combinations(folders, 2):
        if first.is_relative_to(second) or second.is_relative_to(first):
            raise launcher_error(Msg("launcher.overlap", first=first, second=second))
    if args.source and not source.is_dir():
        raise launcher_error(Msg("launcher.missing_source", path=source))
    return LocalSettings(source=source, export_flac=export / "flac", export_mp3=export / "mp3",
                         config=config, static_dir=static, allowed_hosts=HOST, extra_export=extra, local_roots=optional,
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


def window_helper() -> Path:
    if override := os.getenv("FLACFLOW_WINDOW_HELPER"):
        return Path(override).expanduser().resolve()
    return REPO / "desktop" / ("flacflow-window.exe" if os.name == "nt" else "flacflow-window")


def serve(settings, port: int, display: str) -> None:
    import uvicorn

    from .main import create_app

    with socket.socket() as sock:
        option = socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR
        sock.setsockopt(socket.SOL_SOCKET, option, 1)
        sock.bind((HOST, port))
        sock.listen()
        url = f"http://{HOST}:{sock.getsockname()[1]}"

        window = None

        class BrowserServer(uvicorn.Server):
            async def startup(self, sockets=None):
                nonlocal window
                await super().startup(sockets=sockets)
                if self.started:
                    if display == "window":
                        profile = settings.config / "webview"
                        window = subprocess.Popen([window_helper(), url], env={
                            **os.environ, "WEBVIEW2_USER_DATA_FOLDER": str(profile),
                        })
                        print(f"Desktop window at {url}. Close the window to stop.", flush=True)
                    else:
                        print(f"Open {url} in your browser. Press Ctrl+C here to stop.", flush=True)
                    if display == "browser":
                        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

            async def on_tick(self, counter):
                if window is not None and window.poll() is not None:
                    return True
                return await super().on_tick(counter)

        settings.config.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (settings.config / ".launcher.lock").open("ab") as lock:
            try:
                lock_config(lock)
            except (BlockingIOError, PermissionError) as exc:
                raise launcher_error(Msg("launcher.locked", path=settings.config)) from exc
            settings.source.mkdir(parents=True, exist_ok=True)
            server = BrowserServer(uvicorn.Config(create_app(settings), host=HOST, port=port,
                                                  proxy_headers=False, timeout_graceful_shutdown=5))
            try:
                server.run(sockets=[sock])
                if not server.started:
                    raise SystemExit(1)
                if window is not None and window.poll() not in (0, None):
                    raise launcher_error(Msg("launcher.window_failed", status=window.returncode))
            finally:
                if window is not None and window.poll() is None:
                    window.terminate()
                    try:
                        window.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        window.kill()
                        window.wait()


def run_demo(args: argparse.Namespace, static: Path) -> None:
    script = Path(os.getenv("FLACFLOW_SAMPLE_SCRIPT", REPO / "scripts" / "make_samples.py")).resolve()
    if not script.is_file():
        raise launcher_error(Msg("launcher.missing_generator", path=script))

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
            serve(settings, args.port, args.display)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main(argv: list[str] | None = None) -> int:
    p = parser()
    args = p.parse_args(argv)
    if not 0 <= args.port <= 65535:
        p.error("--port must be between 0 and 65535")
    if args.demo and any((args.source, args.export, args.config, args.extra_export_root, args.archive, args.reference)):
        p.error("--demo creates its own folders. Omit --source, --export, --extra-export-root, --archive, --reference and --config.")
    try:
        static = preflight()
        if args.display == "window" and not window_helper().is_file():
            raise launcher_error(Msg("launcher.missing_window"))
        if args.demo:
            run_demo(args, static)
            return 0
        settings = local_settings(args, data_home(), static)
        serve(settings, args.port, args.display)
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
