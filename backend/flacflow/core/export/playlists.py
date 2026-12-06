"""Playlist ``.m3u8`` per album folder (DESIGN 13.11)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Entry:
    path: str  # relative to the playlist's folder, forward slashes
    seconds: float
    artist: str
    title: str
    disc: int
    track: int
    order: int  # tie-break: position in the album


def _line(s: str) -> str:
    return " ".join(s.replace("\r", " ").replace("\n", " ").split())


def build_m3u8(entries: list[Entry]) -> bytes:
    """UTF-8 ``#EXTM3U`` playlist, files in disc/track order (then album order)."""
    out = ["#EXTM3U"]
    for e in sorted(entries, key=lambda e: (e.disc, e.track, e.order)):
        name = _line(e.title) or e.path.rsplit("/", 1)[-1]
        artist = _line(e.artist)
        secs = round(e.seconds) if e.seconds and e.seconds > 0 else -1
        out.append(f"#EXTINF:{secs},{artist + ' - ' if artist else ''}{name}")
        out.append(e.path)
    return ("\n".join(out) + "\n").encode("utf-8")
