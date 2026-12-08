"""Tag comparison, side by side. Nothing is normalized silently: differences that are only a
formatting variant (a date with more precision, trailing spaces, "3" vs "3/12", v2.3 multi-value
joined with "/") are reported as ``equivalent``, never as ``equal``."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from mutagen.apev2 import APENoHeaderError, APEv2
from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus

from ..export.lossy_encoder import atoms_to_tags

ENCODINGS = {0: "ISO-8859-1", 1: "UTF-16", 2: "UTF-16BE", 3: "UTF-8"}
_DATE_KEYS = {"TDRC", "TYER", "TDRL", "TDOR"}


def _frame_key(fr) -> str:  # noqa: ANN001
    k = fr.FrameID
    if k == "TXXX":
        return f"TXXX:{fr.desc}"
    if k in ("COMM", "USLT"):
        return f"{k}:{fr.desc}:{fr.lang}"
    if k == "WXXX":
        return f"WXXX:{fr.desc}"
    if k == "PRIV":
        return f"PRIV:{fr.owner}"
    if k == "UFID":
        return f"UFID:{fr.owner}"
    return k


def _frame_values(fr) -> list[str]:  # noqa: ANN001
    if hasattr(fr, "text"):
        t = fr.text
        return [str(x) for x in t] if isinstance(t, list) else [str(t)]
    if hasattr(fr, "url"):
        return [str(fr.url)]
    if hasattr(fr, "data") and not hasattr(fr, "mime"):
        return [f"<{len(fr.data)} byte>"]
    return [str(fr)]


def read_tags(path: Path, kind: str) -> dict[str, Any]:
    """``{"kind", "version", "frames": {key: {values, encoding}}, "id3v1", "apev2"}``."""
    if kind == "mp3":
        try:
            id3 = ID3(path)
        except ID3NoHeaderError:
            return {"kind": "mp3", "version": None, "frames": {}, "id3v1": _has_v1(path), "apev2": _has_ape(path)}
        frames: dict[str, Any] = {}
        for fr in id3.values():
            if fr.FrameID == "APIC":
                continue  # the cover has its own section
            key = _frame_key(fr)
            frames[key] = {
                "values": _frame_values(fr),
                "encoding": ENCODINGS.get(getattr(fr, "encoding", -1)),
            }
        return {"kind": "mp3", "version": ".".join(map(str, id3.version)), "frames": frames,
                "id3v1": _has_v1(path), "apev2": _has_ape(path)}  # fmt: skip
    if kind in ("aac", "alac"):
        f4 = MP4(path)
        frames = {k: {"values": v, "encoding": "UTF-8"} for k, v in atoms_to_tags(f4.tags or {}).items()}
        return {"kind": kind, "version": "MP4 atoms", "frames": frames, "id3v1": False,
                "apev2": False, "vendor": None}  # fmt: skip
    if kind == "opus":
        fo = OggOpus(path)
        frames = {}
        for k, v in (fo.tags or []):
            if str(k).upper() == "METADATA_BLOCK_PICTURE":
                continue  # the cover has its own section
            e = frames.setdefault(str(k).upper(), {"values": [], "encoding": "UTF-8"})
            e["values"].append(str(v))
        return {"kind": "opus", "version": "Vorbis comment", "frames": frames, "id3v1": False,
                "apev2": False, "vendor": getattr(fo.tags, "vendor", None)}  # fmt: skip
    f = FLAC(path)
    frames = {}
    for k, v in (f.tags or []):
        e = frames.setdefault(str(k).upper(), {"values": [], "encoding": "UTF-8"})
        e["values"].append(str(v))
    return {"kind": "flac", "version": "Vorbis comment", "frames": frames, "id3v1": False,
            "apev2": False, "vendor": f.tags.vendor if f.tags is not None else None}  # fmt: skip


def _has_v1(path: Path) -> bool:
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        if fh.tell() < 128:
            return False
        fh.seek(-128, 2)
        return fh.read(3) == b"TAG"


def _has_ape(path: Path) -> bool:
    try:
        APEv2(path)
        return True
    except APENoHeaderError:
        return False
    except Exception:  # noqa: BLE001
        return False


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).strip()


def _pair(s: str) -> tuple[int, int | None] | None:
    m = re.fullmatch(r"\s*0*(\d+)\s*(?:/\s*0*(\d+))?\s*", s)
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else None) if m else None


def _equivalent(key: str, a: list[str], b: list[str]) -> bool:
    """Same information, different formatting (never called for byte-equal values)."""
    ja, jb = "/".join(_norm(x) for x in a), "/".join(_norm(x) for x in b)
    if ja == jb:
        return True
    if key.split(":")[0] in _DATE_KEYS and a and b:
        ya, yb = re.match(r"\d{4}", _norm(a[0])), re.match(r"\d{4}", _norm(b[0]))
        if ya and yb and ya.group(0) == yb.group(0):
            da, db = _norm(a[0]), _norm(b[0])
            return da.startswith(db) or db.startswith(da)
    if key in ("TRCK", "TPOS", "TRACKNUMBER", "DISCNUMBER") and a and b:
        pa, pb = _pair(a[0]), _pair(b[0])
        if pa and pb and pa[0] == pb[0] and (pa[1] is None or pb[1] is None or pa[1] == pb[1]):
            return True
    return False


def compare_tags(ref: dict[str, Any], ours: dict[str, Any]) -> dict[str, Any]:
    rf, of = dict(ref["frames"]), dict(ours["frames"])
    # keys match case-insensitively (Vorbis) / by TXXX description casefolded
    rk = {k.casefold(): k for k in rf}
    ok = {k.casefold(): k for k in of}
    # TYER (v2.3) and TDRC (v2.4) hold the same date
    if "tyer" in rk and "tdrc" in ok and "tdrc" not in rk and "tyer" not in ok:
        ok["tyer"] = ok.pop("tdrc")
    elif "tdrc" in rk and "tyer" in ok and "tyer" not in rk and "tdrc" not in ok:
        ok["tdrc"] = ok.pop("tyer")
    rows = []
    for ck in list(rk) + [k for k in ok if k not in rk]:
        a, b = rf.get(rk[ck]) if ck in rk else None, of.get(ok[ck]) if ck in ok else None
        key = rk.get(ck) or ok[ck]
        row: dict[str, Any] = {
            "key": key,
            "ref": a["values"] if a else None, "ours": b["values"] if b else None,
            "ref_encoding": a["encoding"] if a else None, "ours_encoding": b["encoding"] if b else None,
        }  # fmt: skip
        if a is None:
            row["status"] = "only_ours"
        elif b is None:
            row["status"] = "only_ref"
        elif a["values"] == b["values"]:
            row["status"] = "equal"
        elif _equivalent(key.upper() if ":" not in key else key, a["values"], b["values"]):
            row["status"] = "equivalent"
        else:
            row["status"] = "different"
        rows.append(row)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {
        "rows": rows,
        "counts": counts,
        "ref": {k: ref.get(k) for k in ("version", "id3v1", "apev2", "vendor")},
        "ours": {k: ours.get(k) for k in ("version", "id3v1", "apev2", "vendor")},
        "encodings": {
            "ref": sorted({r["ref_encoding"] for r in rows if r["ref_encoding"]}),
            "ours": sorted({r["ours_encoding"] for r in rows if r["ours_encoding"]}),
        },
    }


def tags_have_real_differences(cmp: dict[str, Any]) -> bool:
    c = cmp["counts"]
    return bool(c.get("different") or c.get("only_ref") or c.get("only_ours")) or (
        cmp["ref"]["id3v1"] != cmp["ours"]["id3v1"]
        or cmp["ref"]["apev2"] != cmp["ours"]["apev2"]
        or cmp["ref"]["version"] != cmp["ours"]["version"]
    )
