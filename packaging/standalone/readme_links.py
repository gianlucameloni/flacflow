"""Resolve documentation links while the checkout is available to the packager."""

import re
from pathlib import Path
from urllib.parse import urlsplit


def render_readme(document: Path, revision: str) -> str:
    ref = f"v{revision}" if re.fullmatch(r"\d+\.\d+\.\d+", revision) else revision
    base = f"https://github.com/gianlucameloni/flacflow/blob/{ref}/docs/"

    def resolve(match: re.Match[str]) -> str:
        target = match[1]
        url = urlsplit(target)
        if url.scheme or url.netloc or not url.path:
            return match[0]
        if not (document.parent / url.path).is_file():
            raise ValueError(f"{document.name} links to missing document {target}")
        return f"]({base}{target})"

    return re.sub(r"\]\(([^)]+)\)", resolve, document.read_text(encoding="utf-8"))
