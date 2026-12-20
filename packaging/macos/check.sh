#!/bin/bash
# Test the copy Finder installs, not the staging directory.
set -euo pipefail
version=${1:?Pass X.Y.Z}
src="$PWD/packaging/macos"
cd standalone-artifacts
shasum -a 256 -c FlacFlow-macos-arm64.dmg.sha256
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
swiftc "$src/tests/main.swift" "$src/Startup.swift" "$src/NowPlaying.swift" -o "$work/folder-tests"
"$work/folder-tests"
mkdir "$work/volume" "$work/Test 音楽"
hdiutil attach -nobrowse -readonly -mountpoint "$work/volume" FlacFlow-macos-arm64.dmg
trap 'hdiutil detach "$work/volume"; rm -rf "$work"' EXIT
app="$work/Test 音楽/FlacFlow.app"
ditto "$work/volume/FlacFlow.app" "$app"
codesign --verify --deep --strict --verbose=2 "$app"
test "$(plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")" = "$version"
lipo "$app/Contents/MacOS/FlacFlow" -verify_arch arm64
test "$(cat "$app/Contents/Resources/FlacFlow/VERSION")" = "$version"
(cd "$app/Contents/Resources/FlacFlow" && sh flacflow.sh --version) | grep -Fx "FlacFlow $version"
