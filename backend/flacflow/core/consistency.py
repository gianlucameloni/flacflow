"""Read-only comparison of existing copies against a frozen export configuration."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import re
import threading
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from mutagen.flac import FLAC, Picture
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..db.models import EncoderProfile, ExportProfile, Rule
from ..settings import Settings
from . import general, replaygain, tag_formats, tag_schema, template
from . import tags as T
from .compare.tagscmp import _has_v1
from .convert import _id3_to_tags, _split_pair
from .covers import MAX_IMAGE_BYTES, inspect_image
from .export import planner, profiles
from .export.artist_tags import project_artists
from .export.lossy_encoder import atoms_to_tags
from .intl_compose import KEEP_MODES, ORIGINAL_MODES
from .rules import (
    canonicalize_genres,
    check_consistency,
    check_required,
    normalize_unicode,
    pad_numbers,
    tag_blacklist,
    tag_whitelist,
)
from .rules.base import AlbumContext, TrackState
from .scan import disc_number

Group = Literal["paths", "required", "extra", "formats", "artists", "album", "covers", "gain"]
Json = dict[str, Any]
TRANSFORMS = {m.RULE.type: m for m in (normalize_unicode, canonicalize_genres, pad_numbers)}
RULES = {r.RULE.type: r for r in (
    check_consistency, check_required, tag_whitelist, tag_blacklist
)} | TRANSFORMS
GAIN = set(replaygain.RG_KEYS + replaygain.R128_KEYS)


class Options(BaseModel):
    profile_id: int
    checks: list[Group] = Field(min_length=1, max_length=8)
    flac: Literal["auto", "flac", "flac_lite"] = "auto"
    overrides: dict[Literal["flac", "mp3", "aac", "opus", "alac"], int] = Field(default_factory=dict)


@dataclass
class Policy:
    snapshot: Json
    destinations: dict[str, profiles.DestinationConfig]
    sanitize: template.SanitizeConfig
    checks: set[str]
    rules: list[Json]
    disc: re.Pattern[str]
    transforms: list[tuple[int, Any, BaseModel]]

    @property
    def token(self) -> str:
        return hashlib.sha256(json.dumps(self.snapshot, sort_keys=True).encode()).hexdigest()


def policy(session: Session, settings: Settings, options: Options) -> Policy | None:
    profile = session.get(ExportProfile, options.profile_id)
    if not profile:
        return None
    schema = tag_schema.get_schema(session)
    rules = []
    transforms = []
    for rule in session.exec(select(Rule).where(Rule.pipeline == "common", Rule.enabled).order_by(Rule.position)):
        if rule.type not in RULES:
            continue
        params = RULES[rule.type].Params.model_validate(tag_schema.resolve_params(rule.type, rule.params, schema))
        if rule.type in TRANSFORMS:
            transforms.append((rule.id, TRANSFORMS[rule.type], params))
        rules.append(dict(id=rule.id, type=rule.type, **params.model_dump()))
    if not any(r["type"] == "check_required" for r in rules):
        rules.append(dict(id=None, type="check_required", **check_required.Params().model_dump()))
    if not any(r["type"] == "check_consistency" for r in rules):
        rules.append(dict(id=None, type="check_consistency", **check_consistency.Params(from_schema=True, tags=schema["album"]).model_dump()))
    destinations = {}
    display = {}
    # A phone destination has one codec. Allow other profiles to supply the
    # missing codecs without ever treating an ALAC copy as an AAC export.
    for key in ("flac", "flac_lite", "mp3", "opus", "aac", "alac"):
        codec = "flac" if key == "flac_lite" else key
        dest = "opus" if key in ("aac", "alac") else key
        selected = session.get(ExportProfile, options.overrides.get(codec, profile.id))
        if not selected:
            return None
        cfg = profiles.load_configs(selected)[dest]
        if getattr(cfg, "codec", codec) != codec:
            continue
        destinations[key] = cfg
        base = Path(cfg.base_path) if cfg.base_path else settings.default_base_opt(dest)
        display[key] = dict(
            profile=selected.name, profile_id=selected.id, enabled=cfg.enabled, base=str(base.resolve()) if base else "", template=cfg.template,
            codec=getattr(cfg, "codec", "flac" if key == "flac_lite" else key),
            artist_mode=cfg.artist_mode, artist_separator=cfg.artist_separator, intl_titles=cfg.intl_titles,
            replaygain=cfg.replaygain, cover=asdict(cfg.embedded_options()),
            folder_cover=asdict(cfg.folder_options()) if cfg.cover_jpg else None,
        )
        if isinstance(cfg, profiles.Mp3Config):
            enc = session.get(EncoderProfile, cfg.encoder_profile_id) if cfg.encoder_profile_id else None
            display[key].update(encoder=enc.name if enc else None, encoder_id=cfg.encoder_profile_id,
                                id3=enc.id3_version if enc else None, id3v1=enc.id3v1 if enc else None)
    clean = profiles.sanitize_config(session)
    snapshot = dict(profile=profile.name, **options.model_dump(), schema=schema, rules=rules,
                    precision=tag_formats.get_date_precision(session), sanitize=asdict(clean),
                    intl_format=profiles.get_intl_format(session), destinations=display,
                    cover_min=general.get_cover_min_side(session), cover_names=general.get_cover_names(session),
                    disc_regex=general.get_disc_regex(session, settings))
    return Policy(snapshot, destinations, clean, set(options.checks), rules, re.compile(snapshot["disc_regex"], re.I), transforms)


@dataclass
class Record:
    path: Path
    row: Json
    tags: T.Tags = field(default_factory=dict)
    rate: int | None = None
    depth: int | None = None
    disc: int | None = None
    destination: str = ""

    def issue(self, group: str, key: str, actual: Any, expected: Any,
              state: str = "different", rule: int | None = None) -> None:
        self.row["issues"].append(dict(group=group, key=key, actual=actual, expected=expected, state=state, rule=rule))


def _presence(record: Record, p: Policy) -> None:
    tags = record.tags
    for rule in p.rules:
        fields = {k.upper() for k in rule.get("tags", [])}
        if rule["type"] == "check_required" and "required" in p.checks:
            for field_name, state in (("tags", "different"), ("recommended", "review")):
                for key in rule[field_name]:
                    values = tags.get(key.upper())
                    if not any(v.strip() for v in values or []):
                        record.issue("required", key.upper(), values, field_name, state, rule["id"])
        if rule["type"] in ("tag_blacklist", "tag_whitelist") and "extra" in p.checks:
            for key, values in tags.items():
                if key in GAIN or key in ("ARTISTS", "ALBUMARTISTS") or T.is_original_key(key):
                    continue
                excluded = key in fields if rule["type"] == "tag_blacklist" else key not in fields and not T.is_intl_key(key)
                if excluded:
                    record.issue("extra", key, [v[:256] for v in values[:4]], rule["type"], "different", rule["id"])
    if "extra" in p.checks and not any(r["type"] == "tag_whitelist" for r in p.rules):
        known = set(tag_schema.whitelist_tags(p.snapshot["schema"])) | GAIN | set(tag_formats.FORMATS)
        for key in sorted(tags.keys() - known):
            if not T.is_original_key(key) and not any(i["key"] == key for i in record.row["issues"]):
                record.issue("extra", key, tags[key][:4], "unlisted", "review")
    if "formats" in p.checks:
        for rule_id, module, params in p.transforms:
            if module is pad_numbers and record.row["format"] in ("aac", "alac"):
                continue  # Numeric atoms cannot retain zero padding.
            track = TrackState(0, record.path.name, record.row["path"], record.path.parent.name, None, record.disc, tags, [])
            context = AlbumContext(0, "", "", None, [track])
            projected = module.run(context, params).tracks[0].tags
            for key, values in tags.items():
                if projected.get(key) != values:
                    record.issue("formats", key, values, projected.get(key), "different", rule_id)
        for key in sorted(tags.keys() & tag_formats.FORMATS.keys()):
            for value in tags[key]:
                if value.strip() and not tag_formats.FORMATS[key].is_valid(value, p.snapshot["precision"]):
                    record.issue("formats", key, value, tag_formats.canonical(key, value, p.snapshot["precision"]))


def _paths(records: list[Record], root: Path, p: Policy, multi: bool, targets: dict[str, list[Record]]) -> None:
    for r in records:
        if not r.destination:
            continue
        dest = p.snapshot["destinations"][r.destination]
        base = Path(dest["base"]) if dest["base"] and r.path.is_relative_to(dest["base"]) else root
        old = r.path.relative_to(base).as_posix()
        ext = r.path.suffix[1:].lower()
        original = dict(r.tags)
        for k in T.INTL_BASES:
            if k + "_ORIGINAL" in r.tags:
                original[k] = r.tags[k + "_ORIGINAL"]
        ctx = template.TemplateContext(tags=r.tags, orig_tags=original, multidisc=multi, ext=ext, samplerate=r.rate,
                                       bitdepth=r.depth, suggested_disc=r.disc)
        new, errors, warnings = planner.render_output(dest["template"], ctx, p.sanitize, ext)
        variables = re.findall(r"\b(title|album|artist|albumartist)_orig\b", dest["template"], re.I)
        unknown = any(dest["intl_titles"] not in ("off", "keep", "off_both") and
                      not r.tags.get(key.upper() + "_ORIGINAL") for key in variables)
        if errors or unknown or re.search(r"\bprovider\b", dest["template"], re.I):
            r.issue("paths", "path", old, errors or None, "unknown")
            continue
        if warnings:
            r.issue("paths", "path", old, warnings, "unknown")
            continue
        if new != old:
            for key, a, b in (("filename", Path(old).name, Path(new).name),
                              ("directory", Path(old).parent.as_posix(), Path(new).parent.as_posix())):
                if a != b:
                    r.issue("paths", key, a, b)
        targets[planner._norm_key(str(base / new))].append(r)


def _destination(r: Record, p: Policy) -> str:
    codec = r.row["format"]
    choices = {k: v for k, v in p.snapshot["destinations"].items() if v["codec"] == codec and v["enabled"]}
    if codec == "flac" and p.snapshot["flac"] != "auto":
        return p.snapshot["flac"] if p.snapshot["flac"] in choices else ""
    if len(choices) == 1:
        return next(iter(choices))
    inside = [key for key, d in choices.items() if d["base"] and r.path.is_relative_to(d["base"])]
    return inside[0] if len(inside) == 1 else ""


def _artists(r: Record, p: Policy, cfg: profiles.DestinationConfig, version: str) -> None:
    tags = r.tags
    # Compare grouping only. The copy may already contain composed translations.
    expected = project_artists(tags, tags, cfg.model_copy(update={"intl_titles": "off"}), p.snapshot["intl_format"], version)
    for base in ("ARTIST", "ALBUMARTIST"):
        plural = base + "S"
        names = tags.get(plural, [])
        credit = tags.get(base, [])
        if not (credit or names):
            continue
        physical = {"ARTIST": "TPE1", "ALBUMARTIST": "TPE2", plural: "TXXX:" + plural}
        if r.row["format"] in ("aac", "alac"):
            physical = {"ARTIST": "©ART", "ALBUMARTIST": "aART", plural: "----:com.apple.iTunes:" + plural}
        elif r.row["format"] != "mp3":
            physical = {}
        r.row.setdefault("credits", {}).update({physical.get(k, k): tags[k] for k in (base, plural) if k in tags})
        for key in (base, plural):
            found = tags.get(key, [])
            wanted = expected.get(key, [])
            if found != wanted:
                r.issue("artists", physical.get(key, key), found, wanted)
        if cfg.artist_mode in ("primary_list", "credit_list") and not names and len(credit) == 1 and re.search(
            r"\s(?:&|feat\.?|ft\.?|with|x)\s|[;,/]", credit[0], re.I
        ) and not (version == "2.3" and not cfg.artist_separator):
            r.issue("artists", physical.get(base, base), credit, None, "unknown")
        if version == "2.3" and names and cfg.artist_separator and cfg.artist_separator not in names[0] and re.search(r"[,;/]", names[0]):
            r.issue("artists", physical[plural], names, cfg.artist_separator, "unknown")


def _gain(r: Record, mode: str) -> None:
    keys = replaygain.R128_KEYS if r.row["format"] == "opus" else replaygain.RG_KEYS[:4]
    expected = set(keys[:{"off": 0, "track": len(keys)//2, "album": len(keys)}[mode]])
    for key in sorted(expected | (r.tags.keys() & GAIN)):
        values = r.tags.get(key, [])
        pattern = r"[+-]?\d+" if key.startswith("R128") else r"[+-]?\d+(?:\.\d+)?" + (r"\s*dB" if key.endswith("GAIN") else "")
        if key not in expected or len(values) != 1 or not re.fullmatch(pattern, values[0].strip(), re.I):
            r.issue("gain", key, values, mode, "different" if values else "review")


def _covers(r: Record, data: list[bytes], p: Policy, cfg: profiles.DestinationConfig, cache: Json) -> None:
    def check(key: str, raw: bytes, external: bool = False) -> None:
        opts = cfg.folder_options() if external else cfg.embedded_options()
        try:
            img = inspect_image(raw)
        except Exception as exc:
            r.issue("covers", key, type(exc).__name__, None, "error")
            return
        actual = f"{img.width}×{img.height} {img.mime}"
        if opts.mode != "source" and max(img.width, img.height) > opts.max_px:
            r.issue("covers", key, actual, f"≤ {opts.max_px} px")
        if opts.mode == "usb" and len(raw) > opts.max_kib * 1024:
            r.issue("covers", key, len(raw), f"≤ {opts.max_kib * 1024} B")
        if (external or opts.mode == "usb") and img.mime != "image/jpeg":
            r.issue("covers", key, actual, "image/jpeg")
        if min(img.width, img.height) < p.snapshot["cover_min"]:
            r.issue("covers", key, actual, f"≥ {p.snapshot['cover_min']} px", "review")

    if not data:
        r.issue("covers", "embedded", None, "cover", "review")
    if len(data) > 1 and r.destination != "flac":
        r.issue("covers", "embedded", len(data), 1, "review")
    for raw in data:
        check("embedded", raw)
    if cfg.cover_jpg:
        path = r.path.parent / "cover.jpg"
        if path not in cache:
            start = len(r.row["issues"])
            if not path.is_symlink() and path.is_file() and path.stat().st_size <= MAX_IMAGE_BYTES:
                check("cover.jpg", path.read_bytes(), True)
            else:
                found = [f.name for f in path.parent.iterdir() if f.stem.lower() in p.snapshot["cover_names"]
                         and f.suffix.lower() in (".jpg", ".jpeg", ".png")]
                r.issue("covers", "cover.jpg", found, "cover.jpg", "different" if data else "review")
            cache[path] = r.row["issues"][start:]
        else:
            r.row["issues"].extend(cache[path])


def _read(r: Record, p: Policy, cache: Json) -> None:
    path = r.path
    suffix = path.suffix.lower()
    fmt = suffix[1:]
    pictures = []
    audio = {".flac": FLAC, ".mp3": MP3, ".opus": OggOpus, ".m4a": MP4}[suffix](path)
    r.rate = 48000 if suffix == ".opus" else audio.info.sample_rate
    r.depth = getattr(audio.info, "bits_per_sample", None)
    if suffix == ".mp3":
        id3 = audio.tags
        tags, pics = _id3_to_tags(id3 or {})
        pictures = [pic.data for pic in pics]
        r.row["id3"] = ".".join(map(str, id3.version[:2])) if id3 else None
        if "extra" in p.checks:
            want_v1 = p.snapshot["destinations"]["mp3"]["id3v1"]
            if want_v1 is not None and p.destinations["mp3"].enabled and (v1 := _has_v1(path)) != want_v1:
                r.issue("extra", "ID3v1", v1, want_v1)
        if id3 and "extra" in p.checks and p.destinations["mp3"].enabled:
            from .export.id3 import SIMPLE_FRAMES
            for key, frame in SIMPLE_FRAMES.items():
                if f"TXXX:{key}" in id3:
                    r.issue("extra", key, f"TXXX:{key}", frame.__name__)
    elif suffix == ".m4a":
        fmt = "alac" if "alac" in audio.info.codec.lower() else "aac"
        tags = atoms_to_tags(audio.tags or {})
        pictures = list((audio.tags or {}).get("covr", []))
    else:
        tags = {k.upper(): list(v) for k, v in (audio.tags or {}).items()}
        if suffix == ".flac":
            pictures = [pic.data for pic in audio.pictures]
        else:
            blocks = tags.pop("METADATA_BLOCK_PICTURE", [])
            if "covers" in p.checks:
                pictures = [Picture(base64.b64decode(b)).data for b in blocks]
    r.tags = {k.upper(): v for k, v in tags.items()}
    if fmt in ("mp3", "aac", "alac"):
        for stem in ("TRACK", "DISC"):
            _split_pair(r.tags, stem + "NUMBER", stem + "TOTAL")
    r.row["format"] = fmt
    r.destination = _destination(r, p)
    r.row["destination"] = r.destination
    r.disc = disc_number(path.parent.name, p.disc)
    if not any(r.tags.get(key) for key in ("ARTIST", "ALBUMARTIST", "ARTISTS", "ALBUMARTISTS")):
        r.row["skipped"].append("artists")
    if not p.transforms and not r.tags.keys() & tag_formats.FORMATS.keys():
        r.row["skipped"].append("formats")
    _presence(r, p)
    if not r.destination:
        if p.checks & {"paths", "artists", "covers", "gain", "extra"}:
            r.row["skipped"].extend(["paths", "artists", "covers", "gain"])
            r.issue("destination", fmt, None, None, "unknown")
        return
    cfg = p.destinations[r.destination]
    version = p.snapshot["destinations"][r.destination].get("id3", "2.4")
    if fmt == "mp3" and p.checks & {"artists", "extra"}:
        if not version or not cfg.supports_artist_mode(version):
            r.issue("destination", "ID3", r.row["id3"], version, "unknown")
            r.row["skipped"].append("artists")
            version = None
        elif r.row["id3"] != version:
            r.issue("artists" if "artists" in p.checks else "extra", "ID3", r.row["id3"], version)
    if "artists" in p.checks and version:
        _artists(r, p, cfg, version)
    elif "extra" in p.checks and version and (cfg.artist_mode in ("credit_only", "primary_list")
            or (version == "2.3" and not cfg.artist_separator and cfg.artist_mode == "credit_list")):
        for key in ("ARTISTS", "ALBUMARTISTS"):
            if key in r.tags:
                r.issue("extra", key, r.tags[key], "omitted")
    if "extra" in p.checks:
        for key in r.tags:
            if T.is_original_key(key) and cfg.intl_titles not in ORIGINAL_MODES:
                r.issue("extra", key, r.tags[key][:4], "unlisted", "review")
            if key == "SYNCEDLYRICS" or (T.is_intl_key(key) and cfg.intl_titles not in KEEP_MODES):
                r.issue("extra", key, (r.tags[key] or [""])[0][:120], "omitted")
    if "gain" in p.checks:
        _gain(r, cfg.replaygain)
    if "covers" in p.checks:
        _covers(r, pictures, p, cfg, cache)


def _album(group: list[Record], p: Policy) -> None:
    for rule in p.rules:
        if rule["type"] != "check_consistency":
            continue
        missing = {tag.upper() for tag in rule["missing_is_difference"]}
        for key in rule["tags"]:
            key = key.upper()
            values = [tuple(v.strip() for v in r.tags.get(key, []) if v.strip()) for r in group]
            counts = Counter(v for v in values if v or key in missing)
            if len(counts) > 1:
                examples = [list(v) for v, _ in counts.most_common(4)]
                for r, value in zip(group, values, strict=True):
                    if value in counts:
                        r.issue("album", key, list(value), examples, "review", rule["id"])
    numbers = Counter((r.disc or 1, n) for r in group if (n := T.leading_int(T.get_first(r.tags, "TRACKNUMBER"))))
    for r in group:
        n = T.leading_int(T.get_first(r.tags, "TRACKNUMBER"))
        total = T.leading_int(T.get_first(r.tags, "TRACKTOTAL"))
        discs = T.leading_int(T.get_first(r.tags, "DISCTOTAL"))
        if n and numbers[r.disc or 1, n] > 1:
            r.issue("album", "TRACKNUMBER", n, "unique", "review")
        if n and total and n > total:
            r.issue("album", "TRACKNUMBER", n, f"≤ {total}")
        if r.disc and discs and r.disc > discs:
            r.issue("album", "DISCNUMBER", r.disc, f"≤ {discs}")


def _identity(path: Path) -> tuple[int, ...]:
    stat = path.lstat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def scan(root: Path, files: list[Path], p: Policy, cancel: threading.Event,
         progress: Callable[[int], None]) -> list[Json]:
    rows = []
    targets = defaultdict(list)
    cache: Json = {}
    batches = defaultdict(list)
    for path in files:
        if cancel.is_set():
            return []
        parent = path.parent
        if parent != root and disc_number(parent.name, p.disc):
            parent = parent.parent
        batches[parent].append(path)
    for parent, paths in batches.items():
        albums = defaultdict(list)
        cache.clear()
        for path in paths:
            if cancel.is_set():
                return []
            rel = path.relative_to(root).as_posix()
            row = dict(path=rel, format=path.suffix[1:].lower(), album="", destination="", issues=[], skipped=[])
            r = Record(path, row)
            try:
                if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
                    raise ValueError("unavailable")
                before = _identity(path)
                _read(r, p, cache)
                if before != _identity(path):
                    row["issues"].clear()
                    r.issue("read", "changed", None, None, "unknown")
                else:
                    row["album"] = parent.relative_to(root).as_posix()
                    r.disc = T.leading_int(T.get_first(r.tags, "DISCNUMBER")) or r.disc
                    albums[row["album"], row["format"], r.destination, T.get_first(r.tags, "MUSICBRAINZ_ALBUMID")].append(r)
            except Exception as exc:
                row["issues"].clear()
                r.issue("read", "file", type(exc).__name__, None, "error")
            rows.append(row)
            progress(len(rows))
        for group in albums.values():
            if cancel.is_set():
                break
            multi = template.album_is_multidisc([(r.tags, r.disc) for r in group])
            if "paths" in p.checks:
                _paths(group, root, p, multi, targets)
            if "album" in p.checks:
                _album(group, p)
                if len(group) == 1 and not any(i["group"] == "album" for i in group[0].row["issues"]):
                    group[0].row["skipped"].append("album")
            for r in group:
                r.tags.clear()
    for matches in targets.values():
        if cancel.is_set():
            return []
        if len(matches) > 1:
            paths = [r.row["path"] for r in matches[:5]]
            for r in matches:
                r.issue("paths", "collision", paths, "unique")
    for row in rows:
        if any(i["group"] == "read" for i in row["issues"]):
            row["skipped"] = sorted(p.checks)
        else:
            row["skipped"] = sorted(set(row["skipped"]) & p.checks)
        states = {issue["state"] for issue in row["issues"]}
        if not states and not p.checks.difference(row["skipped"]):
            states.add("partial")
        row["status"] = next((s for s in ("error", "different", "unknown", "review", "partial") if s in states), "ok")
    return rows


def csv_rows(report: Json):
    buffer = io.StringIO()
    writer = csv.writer(buffer)

    def line(*cells: str) -> str:
        buffer.seek(0)
        buffer.truncate()
        writer.writerow(["'" + v if v.lstrip().startswith(("=", "+", "-", "@")) or v.startswith(("\r", "\t", "\n")) else v for v in cells])
        return buffer.getvalue()

    yield line("profile", "path", "format", "destination", "status", "group", "field", "actual", "expected", "rule")
    for row in report["files"]:
        for issue in row["issues"] or [{}]:
            yield line(report["policy"]["destinations"].get(row["destination"], report["policy"])["profile"], row["path"], row["format"], row["destination"],
                       issue.get("state", row["status"]), issue.get("group", ""), issue.get("key", ""),
                       json.dumps(issue.get("actual"), ensure_ascii=False), json.dumps(issue.get("expected"), ensure_ascii=False),
                       str(issue.get("rule") or ""))
