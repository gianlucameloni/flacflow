"""Generate the self-hosted Scoop manifest from the exact Windows release ZIP."""
import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path


def manifest(archive, repository, version):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Expected owner/repository")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][\w.-]+)?", version):
        raise ValueError("Expected a release version such as 1.2.3")
    with zipfile.ZipFile(archive) as bundle:
        for entry in ("flacflow.cmd", "Open FlacFlow.cmd", "runtime/python.exe", "audio/bin/ffmpeg.exe"):
            bundle.getinfo("FlacFlow/" + entry)
    with archive.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    homepage = f"https://github.com/{repository}"
    return {
        "version": version,
        "description": "Organize and export a local music library.",
        "homepage": homepage,
        "license": "GPL-3.0-only",
        "architecture": {
            "64bit": {
                "url": f"{homepage}/releases/download/v{version}/{archive.name}",
                "hash": checksum,
                "extract_dir": "FlacFlow",
            }
        },
        "bin": "flacflow.cmd",
        "shortcuts": [["Open FlacFlow.cmd", "FlacFlow"]],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("repository")
    parser.add_argument("version")
    parser.add_argument("--output", type=Path, default=Path("flacflow.json"))
    args = parser.parse_args()
    args.output.write_text(json.dumps(manifest(args.archive, args.repository, args.version), indent=2) + "\n", encoding="utf-8")
