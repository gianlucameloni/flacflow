"""Package tracked sources and a freshly built web UI. No local environments or databases."""
import subprocess
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
dist = root / "frontend/dist"
if not (dist / "index.html").is_file():
    sys.exit("Run npm ci and npm run build in frontend/ first.")
version = sys.argv[1]
sources = subprocess.check_output(
    ["git", "ls-files", "-z", "--", "backend/flacflow", "backend/pyproject.toml",
     "backend/uv.lock", "backend/alembic.ini", "scripts/make_samples.py", "LICENSE"],
    cwd=root,
).decode().split("\0")
with zipfile.ZipFile("flacflow.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    for name in filter(None, sources):
        archive.write(root / name, "FlacFlow/" + name)
    for path in sorted(dist.rglob("*")):
        if path.is_file():
            archive.write(path, "FlacFlow/" + path.relative_to(root).as_posix())
    for name in ("flacflow.cmd", "flacflow.sh"):
        archive.write(root / "packaging" / name, "FlacFlow/" + name)
    archive.write(root / "docs/portable.md", "FlacFlow/README.md")
    archive.writestr("FlacFlow/VERSION", version + "\n")
