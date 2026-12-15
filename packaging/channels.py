"""Check stable pins, or prepare their update from the final portable ZIP."""
import argparse
import hashlib
import re
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "ghcr.io/gianlucameloni/flacflow:"
FORMULA = "Formula/flacflow.rb"
STABLE = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
PINS = {"README.md": 2, "compose.yaml": 1, "container/unraid/my-FlacFlow.xml": 1, "docs/guide/deploy.md": 2}


def replace(text: str, pattern: str, replacement: str, count: int = 1) -> str:
    updated, found = re.subn(pattern, replacement, text, flags=re.MULTILINE)
    if found != count:
        raise ValueError(f"Expected {count} occurrences of {pattern}, found {found}")
    return updated


def prepare(root: Path, archive: Path | None, version: str | None) -> dict[str, str]:
    """Validate all five files before writing any changes."""
    formula = (root / FORMULA).read_text()
    old, = re.findall(rf'^  version "({STABLE})"$', formula, re.MULTILINE)
    digest, = re.findall(r'^  sha256 "([0-9a-f]{64})"$', formula, re.MULTILINE)
    if archive is not None:
        if not version or not re.fullmatch(STABLE, version):
            raise ValueError("Expected a stable version X.Y.Z")
        with ZipFile(archive) as bundle:
            if bundle.read("FlacFlow/VERSION").decode().strip() != version:
                raise ValueError("The ZIP version does not match the release")
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    else:
        version = old
    formula = replace(formula, rf'/releases/download/v{re.escape(old)}/flacflow\.zip"', f'/releases/download/v{version}/flacflow.zip"')
    formula = replace(formula, rf'^  version "{STABLE}"$', f'  version "{version}"')
    updates = {FORMULA: replace(formula, r'^  sha256 "[0-9a-f]{64}"$', f'  sha256 "{digest}"')}
    major, minor, _ = version.split(".")
    series = f"{major}.{minor}"
    previous = old.rsplit(".", 1)[0]
    for name, count in PINS.items():
        text = (root / name).read_text()
        text = replace(text, re.escape(IMAGE + old) + r"(?![.\w-])", IMAGE + version, count)
        if name == "README.md":
            previous_tags = f'The tags `{previous}`, `{old.split(".")[0]}` and `latest`'
            text = replace(text, re.escape(previous_tags), f'The tags `{series}`, `{major}` and `latest`')
        if name == "docs/guide/deploy.md":
            text = replace(text, rf"^{re.escape(IMAGE + previous)} +# latest patch of the {re.escape(previous)} series$",
                           f"{IMAGE + series:<46}# latest patch of the {series} series")
            old_major = old.split(".")[0]
            text = replace(text, rf"^{re.escape(IMAGE + old_major)} +# latest {old_major}\.x$",
                           f"{IMAGE + major:<46}# latest {major}.x")
        updates[name] = text
    return updates


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version")
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if bool(args.version) != bool(args.archive):
        parser.error("Pass both --version X.Y.Z and --archive flacflow.zip, or neither to check consistency")
    updates = prepare(ROOT, args.archive, args.version)
    if args.archive:
        for name, contents in updates.items():
            (ROOT / name).write_text(contents)
    print("Stable pins agree across", ", ".join(updates))


if __name__ == "__main__":
    main()
