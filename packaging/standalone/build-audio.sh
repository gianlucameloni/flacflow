#!/usr/bin/env bash
# Build native audio tools in an empty scratch directory. Usage: build-audio.sh OUTPUT
set -euo pipefail
recipe=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
prefix=$work/prefix
mkdir -p "$out/bin" "$out/sources" "$out/licenses" "$prefix"
cp "$recipe/audio-sources.txt" "$recipe/build-audio.sh" "$out/sources/"
while read -r sha url; do
    archive=$out/sources/${url##*/}
    if [[ ! -f $archive ]]; then curl -fLsS --retry 4 "$url" -o "$archive"; fi
    printf '%s  %s\n' "$sha" "$archive" | shasum -a 256 -c -
    tar -xf "$archive"
done < "$recipe/audio-sources.txt"
export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig" PKG_CONFIG_PATH=''
export CPPFLAGS="-I$prefix/include" LDFLAGS="-L$prefix/lib"
export CFLAGS='-O2 -std=gnu11'
jobs=${BUILD_JOBS:-4}
platform=$(uname -s)
case "$platform" in
    MINGW*|MSYS*)
        export LDFLAGS="$LDFLAGS -static -static-libgcc"
        # UCRT lacks nl_langinfo. FlacFlow writes ID3 tags through Mutagen.
        export am_cv_func_iconv=no
        ;;
esac
(
    cd zlib-1.3.1
    if [[ $platform == MINGW* || $platform == MSYS* ]]; then
        make -f win32/Makefile.gcc -j"$jobs" libz.a
        mkdir -p "$prefix/include" "$prefix/lib"
        cp zlib.h zconf.h "$prefix/include/"
        cp libz.a "$prefix/lib/"
    else
        ./configure --static --prefix="$prefix"
        make -j"$jobs" install
    fi
)
(
    cd opus-1.5.2
    ./configure --prefix="$prefix" --disable-shared --enable-static --disable-extra-programs --disable-doc
    make -j"$jobs" install
)
(
    cd lame-3.100
    # The release predates Apple Silicon. Use the config scripts from the pinned Opus archive.
    cp ../opus-1.5.2/config.guess ../opus-1.5.2/config.sub .
    ./configure --prefix="$prefix" --disable-shared --enable-static --disable-decoder --disable-gtktest
    make -j"$jobs" install
)
(
    cd flac-1.5.0
    ./configure --prefix="$prefix" --disable-shared --enable-static --disable-ogg --disable-cpplibs \
        --disable-examples --disable-doxygen-docs --disable-nls
    if [[ $platform == MINGW* || $platform == MSYS* ]]; then
        # Libtool requires -all-static to link winpthreads into the executable.
        make -j"$jobs" install AM_LDFLAGS=-all-static
        cp "$MINGW_PREFIX/share/licenses/winpthreads/COPYING" "$out/licenses/COPYING.winpthreads"
        pacman -Q "$MINGW_PACKAGE_PREFIX-winpthreads" > "$out/sources/winpthreads.txt"
        echo 'https://github.com/msys2/MINGW-packages/tree/master/mingw-w64-winpthreads' >> "$out/sources/winpthreads.txt"
    else
        make -j"$jobs" install
    fi
)
(
    cd ffmpeg-7.1.3
    ./configure --prefix="$prefix" --disable-autodetect --disable-network --disable-doc --disable-debug \
        --disable-x86asm --disable-ffplay --disable-shared --enable-static --pkg-config-flags=--static \
        --extra-cflags="$CPPFLAGS" --extra-ldflags="$LDFLAGS" --enable-libopus --enable-libmp3lame --enable-zlib \
        --disable-decoders --enable-decoder='aac,alac,dsd*,flac,mp3*,opus,pcm*,vorbis,mjpeg,png' \
        --disable-encoders --enable-encoder='aac,alac,flac,libmp3lame,libopus,pcm*,png,wrapped_avframe' \
        --disable-demuxers --enable-demuxer='aac,aiff,dsdiff,dsf,iff,flac,mov,mp3,ogg,wav,pcm*' \
        --disable-muxers --enable-muxer='adts,aiff,flac,image2,ipod,md5,mov,mp3,mp4,null,ogg,opus,pcm*,wav' \
        --disable-filters --enable-filter='ametadata,volume,aformat,anull,anullsink,anullsrc,aresample,asplit,atrim,concat,ebur128,format,null,scale,showspectrumpic,sine,trim' \
        --disable-devices --enable-indev=lavfi
    make -j"$jobs" install
)
for tool in ffmpeg ffprobe flac lame; do
    if [[ -f $prefix/bin/$tool.exe ]]; then tool=$tool.exe; fi
    cp "$prefix/bin/$tool" "$out/bin/"
done
for dir in ffmpeg-7.1.3 flac-1.5.0 lame-3.100 opus-1.5.2 zlib-1.3.1; do
    mkdir -p "$out/licenses/$dir"
    find "$dir" -maxdepth 1 -type f \( -name 'COPYING*' -o -name 'LICENSE*' \) -exec cp {} "$out/licenses/$dir/" \;
done
