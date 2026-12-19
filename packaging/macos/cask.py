"""Generate the tap entry from the final signed DMG. Commit it after publication."""
import hashlib
import re
import sys
from pathlib import Path


def cask(version: str, dmg: Path) -> str:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected a release version X.Y.Z")
    with dmg.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    return f'''cask "flacflow-desktop" do
  version "{version}"
  sha256 "{checksum}"

  url "https://github.com/gianlucameloni/flacflow/releases/download/v#{{version}}/FlacFlow-macos-arm64.dmg"
  name "FlacFlow"
  desc "Prepare and export purchased FLAC albums"
  homepage "https://github.com/gianlucameloni/flacflow"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "FlacFlow.app"
end
'''


if __name__ == "__main__":
    print(cask(sys.argv[1], Path("standalone-artifacts/FlacFlow-macos-arm64.dmg")), end="")
