#!/usr/bin/env python
"""Generate synthetic sample albums under dev/source/Acquisti (idempotent).

Run with:  uv run --project backend python scripts/make_samples.py [--force] [--dest DIR]
Requires ffmpeg on PATH.
"""

from __future__ import annotations

import argparse
import io
import os
import time
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from mutagen.flac import FLAC, Picture
from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]
MARKER = ".flacflow-samples-v1"

# (sample_rate, bits) -> template flac, created lazily
_templates: dict[tuple[int, int], Path] = {}
_tmp = Path(tempfile.mkdtemp(prefix="flacflow-samples-"))


def template(rate: int, bits: int, freq: int = 440) -> Path:
    key = (rate, bits)
    if key not in _templates:
        out = _tmp / f"t_{rate}_{bits}.flac"
        cmd = [
            "ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
            f"sine=frequency={freq}:duration=2.5:sample_rate={rate}",
            "-ac", "2", "-sample_fmt", "s32" if bits == 24 else "s16",
        ]
        if bits == 24:
            cmd += ["-bits_per_raw_sample", "24"]
        cmd += ["-c:a", "flac", str(out)]
        subprocess.run(cmd, check=True)
        _templates[key] = out
    return _templates[key]


def cover_jpeg(text: str, color: tuple[int, int, int], size: int = 600) -> bytes:
    im = Image.new("RGB", (size, size), color)
    d = ImageDraw.Draw(im)
    for i in range(0, size, 40):
        d.line([(0, i), (i, 0)], fill=tuple(min(255, c + 40) for c in color), width=6)
    d.rectangle([40, size // 2 - 30, size - 40, size // 2 + 30], fill=(0, 0, 0))
    d.text((60, size // 2 - 8), text, fill=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def make_track(
    path: Path,
    tags: list[tuple[str, str]],
    *,
    rate: int = 44100,
    bits: int = 16,
    cover: bytes | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(template(rate, bits), path)
    f = FLAC(path)
    f.clear_pictures()
    if f.tags is None:
        f.add_tags()
    assert f.tags is not None
    del f.tags[:]  # drop ffmpeg's default tags (e.g. ENCODER)
    for k, v in tags:  # append keeps the exact key spelling
        f.tags.append((k, v))
    if cover:
        pic = Picture()
        pic.type = 3
        pic.mime = "image/jpeg"
        pic.desc = "Front"
        pic.data = cover
        pic.width = pic.height = 600
        pic.depth = 24
        f.add_picture(pic)
    f.save()


def make_mp3(path: Path, tags: dict[str, str], cover: bytes, freq: int = 330) -> None:
    """A 320 kbps CBR MP3 (ffmpeg's libmp3lame) with ID3v2.3 tags and an embedded cover, as a shop would sell it."""
    from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, TPOS, TRCK, TYER

    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=2.5:sample_rate=44100",
         "-ac", "2", "-c:a", "libmp3lame", "-b:a", "320k", "-map_metadata", "-1", "-write_id3v2", "0", "-write_xing", "1",
         str(path)],
        check=True,
    )
    id3 = ID3()
    for key, frame in (("title", TIT2), ("artist", TPE1), ("album", TALB), ("track", TRCK), ("disc", TPOS)):
        if key in tags:
            id3.add(frame(encoding=1, text=[tags[key]]))
    if "year" in tags:
        id3.add(TYER(encoding=1, text=[tags["year"]]))
    id3.add(APIC(encoding=1, mime="image/jpeg", type=3, desc="", data=cover))
    id3.save(path, v2_version=3)


def build(dest: Path) -> None:
    acq = dest / "Acquisti"

    # 1. OTOTOY multi-disc in ONE folder: 1_01_Title.flac / 2_01_Title.flac (tags mostly empty)
    base = acq / "2026-12 OTOTOY" / "Night Signals"
    cov = cover_jpeg("Night Signals", (30, 40, 90))
    for disc, titles in {1: ["Opening", "Harbor Lights", "Static"], 2: ["Return", "Afterglow", "Fade Out"]}.items():
        for n, title in enumerate(titles, 1):
            make_track(
                base / f"{disc}_{n:02d}_{title}.flac",
                [("ARTIST", "Yuki Tanaka"), ("ALBUM", "Night Signals"), ("DATE", "2026-11-20"),
                 ("TITLE", f"{title} (Album Version)" if n == 2 else title)],
                rate=48000, cover=cov,
            )

    # 2. Bandcamp: "Artist - Album - 03 Title.flac"; dirty tags; cover.jpg file only
    base = acq / "Bandcamp" / "Glass Harbor - Tidal Maps"
    titles = ["Low Tide", "Salt and Rope", "Lanterns", "Tidal Maps"]
    for n, title in enumerate(titles, 1):
        make_track(
            base / f"Glass Harbor - Tidal Maps - {n:02d} {title}.flac",
            [("artist", "Glass Harbor"), ("Album", "Tidal Maps"), ("Title", title),
             ("TRACKNUMBER", f"{n}/{len(titles)}"), ("date", "2025"),
             ("COMMENT", "Visit https://glassharbor.bandcamp.com"), ("ENCODER", "libFLAC 1.4.3"),
             ("ARTIST", "Glass Harbor (feat. M. Reed)" if n == 3 else "Glass Harbor")],
        )
    (base / "cover.jpg").write_bytes(cover_jpeg("Tidal Maps", (20, 110, 120)))

    # 3. HDtracks: "03 - Title (192kHz24bit).flac" at 96kHz/24bit, embedded cover
    base = acq / "HDtracks" / "Aria Nova - Spectrum"
    cov = cover_jpeg("Spectrum", (120, 40, 100), 1200)
    for n, title in enumerate(["Prism", "Refraction", "Afterimage"], 1):
        make_track(
            base / f"{n:02d} - {title} (192kHz24bit).flac",
            [("ARTIST", "Aria Nova"), ("ALBUM", "Spectrum"), ("TITLE", f"{title} (192kHz24bit)"),
             ("TRACKNUMBER", str(n)), ("DATE", "2024")],
            rate=96000, bits=24, cover=cov,
        )

    # 4. CD1/CD2 subfolders = one album with two discs (no DISCNUMBER tag)
    base = acq / "Qobuz" / "Marlowe Quartet - Live at Dusk"
    cov = cover_jpeg("Live at Dusk", (150, 90, 30))
    for disc in (1, 2):
        for n in range(1, 4):
            make_track(
                base / f"CD{disc}" / f"{n:02d} Set {disc}.{n}.flac",
                [("ALBUMARTIST", "Marlowe Quartet"), ("ARTIST", "Marlowe Quartet"),
                 ("ALBUM", "Live at Dusk"), ("TITLE", f"Set {disc}.{n}"),
                 ("TRACKNUMBER", f"{n}/3"), ("DATE", "2023-06-01")],
                cover=cov if disc == 1 else None,
            )

    # 5. Nested Artist/Album/ structure, plus a loose album; '=' in a value; iTunes junk
    base = acq / "Nested" / "Rina Ocean"
    cov = cover_jpeg("Blue Hours", (10, 70, 150))
    for n, title in enumerate(["E=mc2 (Album Version)", "Deep Blue", "Slow Wave"], 1):
        make_track(
            base / "Blue Hours" / f"{n:02d} {title.replace('=', '-')}.flac",
            [("Artist", "Rina Ocean"), ("ARTIST", "Rina Ocean"), ("Album", "Blue Hours"),
             ("TITLE", title), ("TRACKNUMBER", f"{n}/3"), ("DISCNUMBER", "1/1"), ("DATE", "2022"),
             ("COMMENT", "ripped with a=b=c settings"), ("ITUNNORM", " 00000000 00000000"),
             ("iTunes_CDDB_1", "AB12CD34"), ("ENCODER", "reference libFLAC 1.3.2")],
            cover=cov,
        )
    for n, title in enumerate(["Single Mix", "B-Side"], 1):
        make_track(
            base / "Loose Singles" / f"{title}.flac",
            [("ARTIST", "Rina Ocean"), ("ALBUM", "Loose Singles"), ("TITLE", title),
             ("TRACKNUMBER", str(n))],
            rate=44100,
        )

    # 6. A lossy purchase (DESIGN 18.15): an MP3 album, loaded as it is and exported without re-encoding
    base = acq / "Amazon" / "Lena Moss - Paper Boats"
    cov = cover_jpeg("Paper Boats", (200, 120, 40))
    for n, title in enumerate(["Folded", "Current", "Harbor Bell"], 1):
        make_mp3(
            base / f"{n:02d} {title}.mp3",
            {"title": title, "artist": "Lena Moss", "album": "Paper Boats", "track": f"{n}/3", "year": "2025"},
            cov, freq=330 + 40 * n,
        )

    (dest / MARKER).write_text("ok\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, default=REPO / "dev" / "source")
    ap.add_argument("--force", action="store_true", help="regenerate even if already present")
    args = ap.parse_args()
    if not shutil.which("ffmpeg"):
        print("ffmpeg not found on PATH", file=sys.stderr)
        return 1
    dest: Path = args.dest
    if (dest / MARKER).exists() and not args.force:
        print(f"Samples already present in {dest} (use --force to regenerate)")
        return 0
    samples = dest / "Acquisti"
    if samples.is_symlink() or (dest / MARKER).is_symlink():
        ap.error("Refusing to overwrite a symbolic link")
    if samples.exists():
        if not (dest / MARKER).is_file() or (dest / MARKER).read_text() != "ok\n":
            ap.error("Acquisti already exists and is not a recognised sample folder")
        # A previous demo may contain the user's own purchases. Preserve it even with --force.
        backup = Path(tempfile.mkdtemp(prefix="previous-samples-", dir=dest.parent))
        samples.rename(backup / samples.name)
        print(f"Previous samples preserved in {backup}")
    dest.mkdir(parents=True, exist_ok=True)
    try:
        build(dest)
        settled = time.time() - 120
        for path in [*samples.rglob("*"), samples]:
            os.utime(path, (settled, settled))
    finally:
        shutil.rmtree(_tmp, ignore_errors=True)
    n = sum(1 for _ in (dest / "Acquisti").rglob("*.flac"))
    m = sum(1 for _ in (dest / "Acquisti").rglob("*.mp3"))
    print(f"Generated {n} FLAC and {m} MP3 files in {dest / 'Acquisti'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
