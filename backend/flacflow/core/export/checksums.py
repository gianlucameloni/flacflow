"""Checksum files per album folder (DESIGN 17.9).

``<album folder name>.ffp``
    One line per FLAC, ``filename.flac:<STREAMINFO MD5 as 32 hex digits>``: the format archivists use
    ("FLAC fingerprint"). File names are relative to the folder of the checksum file (disc
    subfolders included) and use forward slashes.
``<album folder name>.md5``
    ``md5sum`` format, one line per audio file: ``<md5 of the whole file>`` + two spaces +
    ``relative/path``. ``md5sum -c`` and every checker that reads it work as they are.

Both are UTF-8, end with a newline and list the audio files only, in disc and track order. They
are written once the audio files of the folder are in place and verified, atomically (temporary
file, then rename).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from pathlib import Path

from ..scan import natural_key

KINDS = ("ffp", "md5")
_MD5_LINE = re.compile(r"^([0-9a-fA-F]{32})( [ *])(.+)$")
_FFP_LINE = re.compile(r"^(.+):([0-9a-fA-F]{32})$")


def wanted(mode: str) -> list[str]:
    """The file kinds a ``checksums`` option asks for (``none`` -> nothing)."""
    return {"ffp": ["ffp"], "md5": ["md5"], "both": ["ffp", "md5"]}.get(mode, [])


def _line_name(name: str) -> str:
    return name.replace("\r", " ").replace("\n", " ")


def build_ffp(entries: list[tuple[str, str]]) -> bytes:
    """``entries``: ``(relative name, STREAMINFO MD5 hex)``."""
    rows = sorted(entries, key=lambda e: natural_key(e[0]))
    return "".join(f"{_line_name(n)}:{m.lower()}\n" for n, m in rows).encode("utf-8")


def build_md5(entries: list[tuple[str, str]]) -> bytes:
    """``entries``: ``(relative name, MD5 of the whole file hex)``."""
    rows = sorted(entries, key=lambda e: natural_key(e[0]))
    return "".join(f"{m.lower()}  {_line_name(n)}\n" for n, m in rows).encode("utf-8")


def file_md5(path: Path, check_cancel: Callable[[], None] | None = None) -> str:
    h = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
            if check_cancel:
                check_cancel()
    return h.hexdigest()


def parse(kind: str, text: str) -> tuple[list[tuple[str, str]], int]:
    """``(entries, ignored lines)`` of a checksum file: ``(name, md5 hex)``. Blank lines and comments
    (``;`` or ``#``) are skipped silently; anything else that does not parse counts as ignored."""
    out: list[tuple[str, str]] = []
    bad = 0
    for raw in text.lstrip("﻿").splitlines():
        line = raw.rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith((";", "#")):
            continue
        if kind == "ffp":
            m = _FFP_LINE.match(line)
            if m:
                out.append((m.group(1).strip(), m.group(2).lower()))
                continue
        else:
            m2 = _MD5_LINE.match(line)
            if m2:
                out.append((m2.group(3), m2.group(1).lower()))
                continue
        bad += 1
    return out, bad
