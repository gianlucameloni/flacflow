# Recover one desktop package

Stable dispatches **Desktop release** once per platform after publishing a GitHub release. A queued Mac runner leaves the portable ZIP, Linux and Windows free to ship.

Open the run named `Desktop <platform> v<version> @ <commit>` in Actions. Check the first failing step before retrying. Use **Re-run failed jobs** for a transient failure. If dispatch failed, run this from a checkout of the repository, substituting the released version and platform.

```sh
version=1.2.3
platform=linux
sha=$(git rev-parse "refs/tags/v$version^{commit}")
gh workflow run desktop.yml --ref main -f platform="$platform" -f version="$version" -f sha="$sha"
```

| Platform | Release files | Actions artifact for review |
| --- | --- | --- |
| portable | flacflow.zip | stable-channels-X.Y.Z |
| linux | flacflow-linux-x64.zip and AppImage | |
| windows | flacflow-windows-x64.zip and flacflow.json for Scoop | |
| macos | flacflow-macos-arm64.zip and signed DMG | homebrew-cask-X.Y.Z |

Each ZIP, AppImage and DMG has a SHA-256 file. A retry checks the published digest, reuses the archive, runs the smoke tests and uploads missing files. If a digest or version differs, inspect the release before taking further action. The workflow never overwrites an asset.

Review the channel patch after both container architectures are available. Review the cask after the DMG is available. Download either artifact within 14 days.
