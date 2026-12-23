#!/bin/bash
set -euo pipefail
# Run from the repository root with the tested standalone archive and final version.
archive="$PWD/standalone-artifacts/flacflow-macos-arm64.zip"
src="$PWD/packaging/macos"
out="$PWD/standalone-artifacts"
v=${1:?Pass X.Y.Z}
[[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
stage="$work/image"
app="$stage/FlacFlow.app"
c="$app/Contents"
r="$c/Resources"
mkdir -p "$c/MacOS" "$r" FlacFlow.iconset
swiftc -target arm64-apple-macosx15.0 "$src/main.swift" "$src/Startup.swift" "$src/NowPlaying.swift" -o "$c/MacOS/FlacFlow"
sips -s format png -z 1024 1024 "$src/../../docs/assets/flacflow.svg" --out logo.png
swift "$src/icon.swift"
cp "$src/desktop.js" "$r/"
for size in 16 32 128 256 512; do
  for scale in 1 2; do
    suffix=""
    if [[ $scale == 2 ]]; then suffix="@2x"; fi
    sips -z $((size*scale)) $((size*scale)) padded.png --out "FlacFlow.iconset/icon_${size}x$size$suffix.png" >/dev/null
  done
done
iconutil -c icns FlacFlow.iconset -o "$r/FlacFlow.icns"
ditto -x -k "$archive" "$r"
echo "$v" > "$r/FlacFlow/VERSION"
cat > "$c/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>FlacFlow</string>
<key>CFBundleIdentifier</key><string>io.github.gianlucameloni.flacflow</string>
<key>CFBundleName</key><string>FlacFlow</string>
<key>CFBundleIconFile</key><string>FlacFlow.icns</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$v</string>
<key>CFBundleVersion</key><string>$v</string>
<key>LSMinimumSystemVersion</key><string>15.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
plutil -lint "$c/Info.plist"
find "$r/FlacFlow" -type f -print0 | xargs -0 file -N -F '|' | awk -F'\\|' '/Mach-O/ {sub(/ \(for architecture .*$/, "", $1);print $1}' | sort -u > binaries.txt
wc -l binaries.txt
while IFS= read -r bin; do
  lipo "$bin" -verify_arch arm64
  codesign -f -s - "$bin"
  codesign --verify --strict "$bin"
done < binaries.txt
codesign -s - "$app"
codesign --verify --strict --deep --verbose=2 "$app"
ln -s /Applications "$stage/Applications"
cd "$out"
dmg=FlacFlow-macos-arm64.dmg
# Spotlight can briefly hold the staging directory while hdiutil reads it.
for attempt in 1 2 3; do
  if hdiutil create -ov -format UDZO -volname 'FlacFlow' -srcfolder "$stage" "$dmg" 2>"$work/create.log"; then
    break
  fi
  cat "$work/create.log" >&2
  if [[ $attempt == 3 ]] || ! grep -qi 'Resource busy' "$work/create.log"; then
    exit 1
  fi
  sleep "$((attempt * 5))"
done
hdiutil verify "$dmg" |tail -2
shasum -a 256 "$dmg" > "$dmg.sha256"
