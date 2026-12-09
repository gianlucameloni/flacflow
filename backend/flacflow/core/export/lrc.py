"""``.lrc`` sidecar of a track with synced lyrics (DESIGN 18.1)."""

from __future__ import annotations

from .. import tags as T


def lrc_text(tags: T.Tags) -> str:
    """The synced lyrics of a track as the content of its ``.lrc`` file: UTF-8 text, ``\\n`` line
    endings, one trailing newline. Empty when the track has none."""
    raw = "\n".join(v for v in T.get_values(tags, "SYNCEDLYRICS") if v)
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    text = "\n".join(line.rstrip() for line in lines).strip("\n")
    return text + "\n" if text.strip() else ""


def lrc_bytes(tags: T.Tags) -> bytes:
    return lrc_text(tags).encode("utf-8")
