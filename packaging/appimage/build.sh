#!/usr/bin/env bash
# Build a type-2 AppImage from the tested Linux x86-64 standalone ZIP.
set -euo pipefail
archive=$1
output=$2
root=$(cd "$(dirname "$0")/../.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
app=$scratch/AppDir
mkdir -p "$app"
unzip -q "$archive" -d "$app"
test -x "$app/FlacFlow/runtime/bin/python3.12"
test -x "$app/FlacFlow/audio/bin/ffmpeg"
cp "$root/packaging/appimage/AppRun" "$app/AppRun"
chmod 755 "$app/AppRun"
cp "$root/packaging/appimage/flacflow.desktop" "$app/"
cp "$root/docs/assets/flacflow.svg" "$app/flacflow.svg"
ln -s flacflow.svg "$app/.DirIcon"
release=20251108
runtime=$scratch/runtime-x86_64
source=$app/FlacFlow/notices/type2-runtime-$release.tar.gz
curl -fsSL --retry 4 "https://github.com/AppImage/type2-runtime/releases/download/$release/runtime-x86_64" -o "$runtime"
curl -fsSL --retry 4 "https://codeload.github.com/AppImage/type2-runtime/tar.gz/refs/tags/$release" -o "$source"
printf '%s  %s\n' '2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d' "$runtime" \
    '4c4f6df4647c9f01f871d7edd3716d8aeeffda9d22ffbebe3fccd95a6ab52c95' "$source" | shasum -a 256 -c -
tar -xOzf "$source" "type2-runtime-$release/LICENSE" > "$app/FlacFlow/notices/LICENSE.AppImage"
mksquashfs "$app" "$scratch/filesystem" -noappend -all-root -no-xattrs -no-progress -comp gzip
cat "$runtime" "$scratch/filesystem" > "$output"
chmod 755 "$output"
