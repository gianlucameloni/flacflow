"""Cover comparison: presence, mime, size, type, sha256 and perceptual (aHash/dHash) distance."""

from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path
from typing import Any

import numpy as np
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from PIL import Image

SIMILAR_DISTANCE = 10  # Hamming distance (of 64 bits) up to which two pictures are "similar"


def _bits(im: Image.Image, w: int, h: int) -> list[int]:
    return [int(v) for v in np.asarray(im.convert("L").resize((w, h), Image.Resampling.LANCZOS)).flatten()]


def ahash(im: Image.Image) -> int:
    px = _bits(im, 8, 8)
    avg = sum(px) / 64
    return sum(1 << i for i, p in enumerate(px) if p >= avg)


def dhash(im: Image.Image) -> int:
    px = _bits(im, 9, 8)
    v = 0
    for r in range(8):
        for c in range(8):
            if px[r * 9 + c] > px[r * 9 + c + 1]:
                v |= 1 << (r * 8 + c)
    return v


def extract_cover(path: Path, kind: str) -> dict[str, Any] | None:
    """Front cover (else the first picture) of an MP3/FLAC/Opus/AAC as ``{data, mime, type, count}``."""
    pics: list[tuple[bytes, str, int]] = []
    if kind == "opus":
        vc = OggOpus(path).tags
        for b64 in (vc.get("METADATA_BLOCK_PICTURE", []) if vc else []):
            try:
                p = Picture(base64.b64decode(b64))
            except Exception:  # noqa: BLE001
                continue
            pics.append((bytes(p.data), p.mime, int(p.type)))
    elif kind in ("aac", "alac"):
        mp4 = MP4(path)
        for c in (mp4.tags or {}).get("covr", []):
            mime = "image/png" if c.imageformat == MP4Cover.FORMAT_PNG else "image/jpeg"
            pics.append((bytes(c), mime, 3))  # MP4 has no picture type: the first one is the front
    elif kind == "mp3":
        try:
            id3 = ID3(path)
        except ID3NoHeaderError:
            return None
        pics = [(a.data, a.mime, int(a.type)) for a in id3.getall("APIC")]
    else:
        pics = [(bytes(p.data), p.mime, int(p.type)) for p in FLAC(path).pictures]
    if not pics:
        return None
    pick = next((p for p in pics if p[2] == 3), pics[0])
    return {"data": pick[0], "mime": pick[1], "type": pick[2], "count": len(pics)}


def describe(cover: dict[str, Any] | None) -> dict[str, Any]:
    if cover is None:
        return {"present": False}
    data = cover["data"]
    out: dict[str, Any] = {
        "present": True, "mime": cover["mime"], "bytes": len(data), "type": cover["type"],
        "count": cover["count"], "sha256": hashlib.sha256(data).hexdigest(),
        "width": 0, "height": 0,
    }  # fmt: skip
    try:
        with Image.open(io.BytesIO(data)) as im:
            out["width"], out["height"] = im.size
            im.load()
            out["_ahash"], out["_dhash"] = ahash(im), dhash(im)
    except Exception:  # noqa: BLE001
        out["unreadable"] = True
    return out


def compare_covers(ref: dict[str, Any] | None, ours: dict[str, Any] | None) -> dict[str, Any]:
    a, b = describe(ref), describe(ours)
    res: dict[str, Any] = {"ref": a, "ours": b}
    if not a["present"] and not b["present"]:
        res["status"] = "none"
    elif a["present"] != b["present"]:
        res["status"] = "only_ref" if a["present"] else "only_ours"
    elif a["sha256"] == b["sha256"]:
        res["status"] = "identical"
    else:
        res["status"] = "different"
        if "_dhash" in a and "_dhash" in b:
            dd = bin(a["_dhash"] ^ b["_dhash"]).count("1")
            ad = bin(a["_ahash"] ^ b["_ahash"]).count("1")
            res["dhash_distance"], res["ahash_distance"] = dd, ad
            if dd <= SIMILAR_DISTANCE and ad <= SIMILAR_DISTANCE:
                res["status"] = "similar"
    res["same_dimensions"] = (a.get("width"), a.get("height")) == (b.get("width"), b.get("height"))
    for d in (a, b):
        d.pop("_ahash", None)
        d.pop("_dhash", None)
    return res
