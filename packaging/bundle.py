"""Package tracked sources and a freshly built web UI. No local environments or databases."""
import subprocess
import sys
import zipfile
from pathlib import Path

from standalone.readme_links import render_readme

root = Path(__file__).resolve().parents[1]
dist = root / "frontend/dist"
if not (dist / "index.html").is_file():
    sys.exit("Run npm ci and npm run build in frontend/ first.")
version = sys.argv[1]
sources = subprocess.check_output(
    ["git", "ls-files", "-z", "--", "backend/flacflow", "backend/pyproject.toml",
     "backend/uv.lock", "backend/alembic.ini", "scripts/make_samples.py",
     "packaging/window/window.cc", "LICENSE"],
    cwd=root,
).decode().split("\0")
with zipfile.ZipFile("flacflow.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    for name in filter(None, sources):
        archive.write(root / name, "FlacFlow/" + name)
    for path in sorted(dist.rglob("*")):
        if path.is_file():
            archive.write(path, "FlacFlow/" + path.relative_to(root).as_posix())
    for name in ("flacflow.cmd", "flacflow.sh", "Open FlacFlow.cmd", "FlacFlow.command", "FlacFlow.desktop"):
        path = root / "packaging" / name
        entry = zipfile.ZipInfo.from_file(path, "FlacFlow/" + name)
        entry.create_system = 3  # Store POSIX modes even when building the ZIP on Windows.
        windows = name.endswith(".cmd")
        entry.external_attr = (0o100644 if windows else 0o100755) << 16
        script = path.read_text(encoding="utf-8")
        archive.writestr(entry, script.replace("\n", "\r\n") if windows else script, zipfile.ZIP_DEFLATED)
    archive.writestr("FlacFlow/README.md", render_readme(root / "docs/portable.md", version))
    archive.writestr("FlacFlow/VERSION", version + "\n")
