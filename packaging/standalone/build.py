"""Assemble the native release with Python 3.12+, uv, npm dependencies and the compiled audio tools."""
import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

from readme_links import render_readme

ROOT = Path(__file__).resolve().parents[2]
TAG = "20261110"
RUNTIMES = {
    ("Darwin", "arm64"): ("macos-arm64", "aarch64-apple-darwin", "2f11b8aa3726bdbd87dd9eb76568412faddf4f47e26913fa45d6a2e424972acd"),
    ("Linux", "x86_64"): ("linux-x64", "x86_64-unknown-linux-gnu", "6a9e62dad033790aef722dbd370e0ce76ce17b73627ba3ae679f537049350b39"),
    ("Windows", "amd64"): ("windows-x64", "x86_64-pc-windows-msvc", "355ee61b8207b91574491b1c6dc9b0ebb4408fc56bfafe498f3ef439314b52dc"),
}


def download(cache, name, url, digest):
    path = cache / name
    if not path.exists():
        subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "4", url, "-o", str(path)], check=True)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            sys.exit(f"SHA256 mismatch for {path}. Remove the cached file and retry.")
    return path


def frontend_notices(destination):
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
    for name, metadata in lock["packages"].items():
        if not name or metadata.get("dev"):
            continue
        package = ROOT / "frontend" / name
        if not package.is_dir() and metadata.get("optional"):
            continue
        dest = destination / name
        dest.mkdir(parents=True)
        (dest / "source.json").write_text(json.dumps(metadata, indent=2))
        for file in package.iterdir():
            if file.is_file() and file.name.lower().startswith(("license", "copying", "notice")):
                shutil.copyfile(file, dest / file.name)


def windows_lame_manifest(app):
    # The MinGW LAME frontend uses narrow Win32 paths. Select UTF-8 for this executable.
    manifest = ROOT / "packaging/standalone/windows-utf8.manifest"
    kit = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10/bin"
    tools = sorted(kit.glob("10.*/x64/mt.exe"), key=lambda path: tuple(map(int, path.parents[1].name.split("."))))
    if not tools:
        sys.exit("Install the Windows 10 or 11 SDK to build the Windows standalone archive.")
    exe = app / "audio/bin/lame.exe"
    subprocess.run([tools[-1], "-nologo", "-manifest", manifest, f"-outputresource:{exe};#1"], check=True)
    shutil.copyfile(manifest, app / "audio/sources" / manifest.name)


def build(args, work):
    label, triple, checksum = RUNTIMES[(platform.system(), platform.machine().lower())]
    name = f"cpython-3.12.16+{TAG}-{triple}-install_only_stripped.tar.gz"
    cache = args.cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    runtime_url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{TAG}/{name}"
    runtime = download(cache, name, runtime_url, checksum)
    source = download(cache, f"pbs-{TAG}.tar.gz", f"https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/refs/tags/{TAG}",
                      "63b8166347616283ee6d3ed449e957bc71b65368bc60945d21ab957e6fcaee49")
    app = work / "FlacFlow"
    with zipfile.ZipFile(args.portable) as archive:
        archive.extractall(work)
        for entry in archive.infolist():
            if entry.external_attr >> 16 & 0o111:
                (work / entry.filename).chmod(0o755)
    with tarfile.open(runtime) as archive:
        archive.extractall(app, filter="data")
    (app / "python").rename(app / "runtime")
    windows = sys.platform == "win32"
    python = app / "runtime" / ("python.exe" if windows else "bin/python3.12")
    # Query the relocated interpreter for its own installation layout.
    site = subprocess.check_output([python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True).strip()
    if not Path(site).resolve().is_relative_to((app / "runtime").resolve()):
        sys.exit(f"Interpreter selected a site-packages directory outside the archive: {site}")
    requirements = work / "requirements.txt"
    subprocess.run(["uv", "export", "--project", str(app / "backend"), "--frozen", "--no-dev", "--no-emit-project",
                    "--output-file", str(requirements), "--quiet"], check=True)
    subprocess.run(["uv", "pip", "install", "--no-deps", "--require-hashes", "--only-binary=:all:", "--python", python,
                    "--target", site, "-r", requirements], check=True)
    subprocess.run([sys.executable, ROOT / "packaging/window/build.py", app / "desktop"], check=True)
    shutil.copytree(args.audio, app / "audio")
    if windows:
        windows_lame_manifest(app)
    for tool in ("flac", "lame", "ffmpeg", "ffprobe"):
        if not (app / "audio/bin" / (tool + (".exe" if windows else ""))).is_file():
            sys.exit(f"Missing native audio tool: {tool}")
    notices = app / "notices"
    notices.mkdir()
    shutil.copyfile(source, notices / source.name)
    with tarfile.open(source) as archive:
        for member in archive:
            parts = Path(member.name).parts
            if len(parts) == 2 and parts[1].startswith("LICENSE") and member.isfile():
                (notices / parts[1]).write_bytes(archive.extractfile(member).read())
    (notices / "python-runtime.txt").write_text(f"{runtime_url}\nSHA256 {checksum}\n")
    frontend_notices(notices / "frontend")
    packages = tomllib.loads((app / "backend/uv.lock").read_text())["package"]
    mutagen = next(p["sdist"] for p in packages if p["name"] == "mutagen")
    sdist = download(cache, mutagen["url"].rsplit("/", 1)[1], mutagen["url"], mutagen["hash"].removeprefix("sha256:"))
    shutil.copy(sdist, notices)
    revision = (app / "VERSION").read_text(encoding="utf-8").strip()
    (app / "README.md").write_text(render_readme(ROOT / "docs/standalone.md", revision), encoding="utf-8")
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / f"flacflow-{label}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
        for file in sorted(app.rglob("*")):
            if file.is_file() and "__pycache__" not in file.parts:
                entry = zipfile.ZipInfo.from_file(file, file.relative_to(work))
                # ZIP extractors on Windows and macOS can discard symlinks. Store the target bytes.
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.create_system = 3
                mode = 0o755 if file.stat().st_mode & 0o111 or file.name in {"FlacFlow.command", "FlacFlow.desktop", "flacflow.sh"} else 0o644
                entry.external_attr = (stat.S_IFREG | mode) << 16
                with file.open("rb") as src, archive.open(entry, "w") as dst:
                    shutil.copyfileobj(src, dst)
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", type=Path, default=Path("flacflow.zip"))
    parser.add_argument("--audio", type=Path, default=Path("audio"))
    parser.add_argument("--output", type=Path, default=Path("standalone-artifacts"))
    parser.add_argument("--cache", type=Path, default=Path(".runtime-cache"))
    with tempfile.TemporaryDirectory() as scratch:
        build(parser.parse_args(), Path(scratch))
