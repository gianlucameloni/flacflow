"""Read-only relationships between tracks. Never feed these hints to purchase decisions."""
import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from . import tags
from .recordings import Recording, _index, _keys
from .versions import normalized

_SUFFIX = re.compile(r"(?:\s*\(([^()]+)\)|\s*\[([^\[\]]+)\]|\s+[-–—]\s+(.+))$")
_VERSION = re.compile(
    r"\b(?:versions?|versión|versione|versão|ver|live|acoustic|acústic[oa]|instrumental|demo|"
    r"remix|mix|edit|mono|stereo|unplugged|alternate|alternative|take|re-?master(?:ed)?)\b|再録|リマスター",
)
_FEAT = re.compile(r"\s+(?:feat(?:uring)?|ft)\.?\s+.+$")
_WORDS = re.compile(r"[^\W_]+")
_PART = re.compile(r"\b(?:[ivxlcdm]+|\d+|part|pt|vol|movement|act|chapter|suite|no)\b")


def _wording(text: str) -> str:
    return " ".join(_WORDS.findall(text.replace("’", "").replace("'", "")))


def _title(text: str) -> tuple[str, str]:
    match = _SUFFIX.search(text)
    if match and match.start():
        suffix = next(value for value in match.groups() if value)
        if _VERSION.search(suffix):
            return _wording(text[:match.start()]), "version"
        if _FEAT.fullmatch(" " + suffix):
            return _wording(text[:match.start()]), "feature"
    return _wording(_FEAT.sub("", text)), "feature" if _FEAT.search(text) else ""


def _artists(item: dict) -> set[str]:
    return {normalized(v) for key in ("ARTIST", "ARTISTS", "ARTIST_INTL", "ARTIST_ORIGINAL")
            for v in tags.get_values(item["tags"], key) if v.strip()}


def _similar(x: str, y: str) -> bool:
    # Keep short titles, movements, language markers and version numbers distinct.
    if min(len(x), len(y)) < 10 or max(len(x), len(y)) > 160 or abs(len(x) - len(y)) > 3:
        return False
    if re.findall(r"\d+", x) != re.findall(r"\d+", y) or _PART.findall(x) != _PART.findall(y) or _VERSION.search(x) or _VERSION.search(y):
        return False
    return min(SequenceMatcher(None, a, b).ratio() for a, b in ((x, y), (y, x))) >= .90


def annotate(left: list[dict], right: list[dict], a: list[Recording], b: list[Recording], matches: dict) -> None:
    """Add reciprocal suggestions only after reserving every strong and ambiguous match."""
    by_left = {row["id"]: row for row in left}
    by_right = {row["id"]: row for row in right}
    used = {target for target, _ in matches.values() if target is not None}
    reserved = set(used)
    if len(used) == len(a) == len(b):
        return
    for kind in ("audio", "MUSICBRAINZ_TRACKID", "ISRC", "provider", "metadata"):
        index = _index(b, kind)
        for x in a:
            if matches.get(x.id, (None, ""))[1] == "uncertain":
                for key in _keys(x, kind):
                    reserved.update(y.id for y in index.get(key, ()))
    for tid in reserved - used:
        by_right[tid]["review"] = True

    names = [{_title(t) for t in row.titles} for row in b]
    by_base = defaultdict(set)
    by_position = defaultdict(set)
    for j, y in enumerate(b):
        if y.id in reserved:
            continue
        for base, _ in names[j]:
            if base:
                by_base[base].add(j)
        if y.position[1]:
            by_position[y.position].add(j)
    positions = {row.id: i for i, row in enumerate(b)}
    candidates = {}
    counts = Counter()
    for i, x in enumerate(a):
        if x.id in matches:
            continue
        artists = _artists(by_left[x.id])
        anchors = [positions[target] - d for d in (-1, 1)
                   if 0 <= i + d < len(a) and a[i + d].position[0] == x.position[0]
                   and (target := matches.get(a[i + d].id, (None, ""))[0]) in positions]
        titles = {_title(t) for t in x.titles}
        possible = set(anchors).union(by_position[x.position])
        for base, _ in titles:
            possible.update(by_base[base])
        for j in possible:
            if not 0 <= j < len(b) or b[j].id in reserved:
                continue
            y = b[j]
            same = bool(x.position[1] and x.position == y.position)
            adjacent = j in anchors and x.position[0] == y.position[0]
            close = bool(x.duration and y.duration and abs(x.duration - y.duration) <= 2)
            exact = bool(x.titles & y.titles)
            bases = [(u, v) for n, u in titles for m, v in names[j] if n and n == m]
            alternate = not exact and any("version" in pair for pair in bases)
            fuzzy = False
            if not exact and not bases:
                if not (close and (same or adjacent)):
                    continue
                fuzzy = any(_similar(n, m) for n, u in titles for m, v in names[j] if not u and not v)
                if not fuzzy:
                    continue
            other = _artists(by_right[y.id])
            shared = bool(artists & other)
            conflict = x.invalid or y.invalid or any(x.ids[k] != y.ids[k] for k in x.ids.keys() & y.ids.keys())
            supported = (same or adjacent or (shared and close)) and not (artists and other and not shared)
            reason = "alternate" if alternate else "likely"
            if x.invalid or y.invalid or not supported or (not alternate and (not close or conflict)) or (fuzzy and not shared):
                reason = "uncertain"
            evidence = ["exact" if exact else "similar" if fuzzy else "base"]
            if same:
                evidence.append("position")
            if adjacent:
                evidence.append("sequence")
            if shared:
                evidence.append("artist")
            if close:
                evidence.append("duration")
            if conflict:
                evidence.append("conflict")
            # Repeated titles may produce many edges. Retain at most one per track.
            counts[y.id] += 1
            by_right[y.id]["review"] = True
            if x.id in candidates:
                by_left[x.id]["review"] = True
            else:
                candidates[x.id] = (y.id, reason, evidence)
    for tid, (target, reason, evidence) in candidates.items():
        if not by_left[tid].get("review") and counts[target] == 1 and reason != "uncertain":
            by_left[tid]["comparison"] = dict(id=target, reason=reason, evidence=evidence)
            by_right[target].pop("review")
        else:
            by_left[tid]["review"] = True
