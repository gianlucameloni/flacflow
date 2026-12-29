"""Encoder/export profiles: validation, seeding and global export settings."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import Engine
from sqlmodel import Session, select

from ...db.models import AppSetting, EncoderProfile, ExportProfile
from ...i18n import LocalizedValueError, Msg
from ...settings import Settings
from ..intl_compose import DEFAULT_FORMAT as DEFAULT_INTL_FORMAT
from ..intl_compose import SETTING_FORMAT as SETTING_INTL_FORMAT
from ..intl_compose import IntlMode
from ..intl_compose import validate_format as validate_intl_format
from ..template import DEFAULT_REPLACEMENTS, SanitizeConfig
from .images import CoverOptions

COVER_PRESETS = (500, 600, 800, 1000, 1200, 1400, 1600, 3000)
LAME_BITRATES = (8, 16, 24, 32, 40, 48, 64, 80, 96, 112, 128, 144, 160, 192, 224, 256, 320)
DEFAULT_TEMPLATE = (
    "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}"
)

PATH_OPTIONS = ("strip_trailing_dots", "collapse_spaces")
SETTING_REPLACEMENTS = "sanitize_replacements"

# file types that can travel with a FLAC album (DESIGN 13.7); "jpg" also stands for ".jpeg"
EXTRA_EXTENSIONS = ("pdf", "cue", "log", "txt", "jpg", "png")
DEFAULT_EXTRA_EXTENSIONS: list[str] = []  # extras are opt-in per profile (DESIGN 13.7)
MANIFEST_NAME = "flacflow.json"
PLAYLIST_EXT = "m3u8"
LRC_EXT = "lrc"

# destination ids (DESIGN 13.11, 14.8): the third one, ``opus``, covers Opus or AAC by its ``codec``;
# the fourth, ``flac_lite``, is a FLAC capped in sample rate and bit depth
DESTINATIONS = ("flac", "mp3", "opus", "flac_lite")
LITE_MAX_COMPRESSION = 8
LITE_DEFAULT_COMPRESSION = 8
CHECKSUM_MODES = ("none", "ffp", "md5", "both")  # DESIGN 17.9
FFP_EXT = "ffp"
MD5_EXT = "md5"
OPUS_DEFAULT_BITRATE = 160
AAC_DEFAULT_BITRATE = 256
OPUS_SAMPLE_RATE = 48000  # Opus always runs at 48 kHz
ArtistMode = Literal["credit_list", "credit_only", "primary_list", "keep"]


class EncoderProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    mode: Literal["vbr", "cbr", "abr"] = "vbr"
    vbr_quality: int = Field(0, ge=0, le=9)
    min_bitrate: int = 64
    max_bitrate: int = 320
    bitrate: int = 320
    crc: bool = False
    id3_version: Literal["2.3", "2.4"] = "2.4"
    id3v1: bool = False

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise LocalizedValueError(Msg("profile.name_empty"))
        return v

    @model_validator(mode="after")
    def _check(self) -> EncoderProfileIn:
        if self.mode == "vbr":
            for label, v in (("profile.bitrate_min", self.min_bitrate), ("profile.bitrate_max", self.max_bitrate)):
                if v not in LAME_BITRATES:
                    raise LocalizedValueError(Msg("profile.bitrate_invalid", label=Msg(label), value=v))
            if self.min_bitrate > self.max_bitrate:
                raise LocalizedValueError(Msg("profile.bitrate_minmax"))
        elif self.mode == "cbr":
            if self.bitrate not in LAME_BITRATES:
                raise LocalizedValueError(Msg("profile.cbr_invalid", value=self.bitrate))
        elif not 8 <= self.bitrate <= 320:
            raise LocalizedValueError(Msg("profile.abr_range"))
        return self


class UsbTarget(BaseModel):
    """Limits for one destination. Paths are relative to its configured base."""
    max_px: int = Field(800, ge=100, le=4096)
    max_kib: int = Field(250, ge=8, le=4096)
    path_bytes: int = Field(240, ge=32, le=4096)
    depth: int = Field(8, ge=1, le=64)


class FolderCover(BaseModel):
    mode: Literal["source", "max"] = "source"
    max_px: int = Field(2000, ge=100, le=10000)
    jpeg_quality: int = Field(95, ge=1, le=100)


class DestinationConfig(BaseModel):
    edition_folders: Literal["off", "compact", "raw"] = "off"
    edition_provider: bool = False
    edition_catalog: bool = False
    edition_country: bool = False
    edition_mastering: bool = False
    edition_omit_standard: bool = False
    enabled: bool = True
    # absolute container path inside an allowed export root (DESIGN 12.6); "" = the default
    base_path: str = ""
    template: str = DEFAULT_TEMPLATE
    cover_mode: Literal["source", "max"] = "source"
    cover_max_px: int = 1000
    jpeg_quality: int = Field(90, ge=1, le=100)
    cover_jpg: bool = False
    usb: UsbTarget | None = None
    folder_cover: FolderCover | None = None
    replaygain: Literal["off", "track", "album"] = "off"  # DESIGN 12.3 ("album" = track + album)
    verify: bool = True  # re-read and check every file after writing it (DESIGN 12.4-A)
    playlist: bool = False  # one <album>.m3u8 per album folder (DESIGN 13.11)
    lrc: bool = True  # <track>.lrc next to every track with SYNCEDLYRICS (DESIGN 18.1)
    intl_titles: IntlMode = "compose"
    compose_work_title: bool = False
    artist_mode: ArtistMode = "credit_list"
    artist_separator: str = ""  # optional separator for the plural artist tags in ID3v2.3

    def embedded_options(self) -> CoverOptions:
        if self.usb is not None:
            return CoverOptions("usb", self.usb.max_px, self.jpeg_quality, self.usb.max_kib)
        return CoverOptions(self.cover_mode, self.cover_max_px, self.jpeg_quality)

    def folder_options(self) -> CoverOptions:
        if self.folder_cover is not None:
            c = self.folder_cover
            return CoverOptions(c.mode, c.max_px if c.mode == "max" else 1000, c.jpeg_quality)
        # Preserve the old linked behavior, but never apply the player's size budget to cover.jpg.
        if self.usb is not None:
            return CoverOptions("source", jpeg_quality=95)
        return self.embedded_options()

    @field_validator("artist_separator")
    @classmethod
    def _artist_separator(cls, v: str) -> str:
        if len(v) > 32 or (v and not v.isprintable()):
            raise LocalizedValueError(Msg("profile.artist_separator_invalid"))
        return v

    @field_validator("base_path")
    @classmethod
    def _base(cls, v: str) -> str:
        v = v.strip()
        if "\x00" in v:
            raise LocalizedValueError(Msg("profile.base_invalid"))
        return v if v in ("", "/") else v.rstrip("/")

    @field_validator("template")
    @classmethod
    def _tpl(cls, v: str) -> str:
        from ..template import validate

        if not v.strip():
            raise LocalizedValueError(Msg("profile.template_empty"))
        err = validate(v)
        if err is not None:
            raise LocalizedValueError(Msg("profile.template_invalid", error=err))
        return v

    @field_validator("cover_max_px")
    @classmethod
    def _px(cls, v: int) -> int:
        if not 100 <= v <= 10000:
            raise LocalizedValueError(Msg("profile.cover_size"))
        return v


class FlacConfig(DestinationConfig):
    """FLAC destination: the common options plus extra files (13.7) and the manifest (13.8)."""

    extra_files: bool = True
    extra_exts: list[str] = Field(default_factory=lambda: list(DEFAULT_EXTRA_EXTENSIONS))
    manifest: bool = False
    # source with an all-zero STREAMINFO MD5 (typical of Qobuz): re-encode it losslessly so the
    # exported file gets a real MD5 (bit-identical PCM checked before publishing)
    fill_md5: bool = True
    # checksum files per album folder (DESIGN 17.9): none | ffp (STREAMINFO MD5) | md5 | both
    checksums: Literal["none", "ffp", "md5", "both"] = "none"

    @field_validator("extra_exts")
    @classmethod
    def _exts(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for e in v:
            e = str(e).strip().lower().lstrip(".")
            if e == "jpeg":
                e = "jpg"
            if e not in EXTRA_EXTENSIONS:
                raise LocalizedValueError(Msg("profile.ext_not_allowed", ext=e))
            if e not in out:
                out.append(e)
        return [e for e in EXTRA_EXTENSIONS if e in out]

    def extra_ext_set(self) -> set[str]:
        """Lower-case file suffixes (with the dot) to copy; empty when the option is off."""
        if not self.extra_files:
            return set()
        out = {f".{e}" for e in self.extra_exts}
        if ".jpg" in out:
            out.add(".jpeg")
        return out


class Mp3Config(DestinationConfig):
    cover_mode: Literal["source", "max"] = "source"
    encoder_profile_id: int | None = None

    def supports_artist_mode(self, id3_version: str) -> bool:
        return self.artist_mode != "primary_list" or id3_version == "2.4"


class OpusConfig(DestinationConfig):
    """Third destination for phones (DESIGN 13.11): Opus (libopus), AAC (native ffmpeg ``aac``) or
    ALAC (lossless, DESIGN 17.8).

    The encoder settings live here, in the destination, and not in a shared encoder profile: this
    destination has one codec at a time and a handful of options, so profiles are not worth it.
    ``None`` for ``mode`` / ``bitrate`` means the codec default (Opus VBR 160 kbps, AAC CBR 256 kbps);
    after validation both are always concrete (ALAC ignores them). ALAC keeps the bit depth and the
    sample rate unless ``limit_rate`` / ``limit_depth`` ask for the reduced FLAC ceilings.
    """

    enabled: bool = False
    codec: Literal["opus", "aac", "alac"] = "opus"
    mode: Literal["vbr", "cbr"] | None = None
    bitrate: int | None = None  # kbps (Opus: target of the VBR; AAC: CBR rate)
    aac_quality: float = Field(1.0, ge=0.1, le=2.0)  # native aac -q:a, used by AAC VBR only
    limit_rate: bool = False  # ALAC only: cap the rate at 44.1 / 48 kHz (by family)
    limit_depth: bool = False  # ALAC only: cap the depth at 16 bit (dither)

    @model_validator(mode="after")
    def _defaults(self) -> OpusConfig:
        if self.mode is None:
            self.mode = "vbr" if self.codec == "opus" else "cbr"
        if self.bitrate is None:
            self.bitrate = OPUS_DEFAULT_BITRATE if self.codec == "opus" else AAC_DEFAULT_BITRATE
        if self.codec != "alac":
            lo, hi = (6, 510) if self.codec == "opus" else (32, 512)
            if not lo <= self.bitrate <= hi:
                raise LocalizedValueError(Msg("profile.lossy_bitrate", codec=self.codec.upper(), lo=lo, hi=hi))
        return self

    @property
    def lossless(self) -> bool:
        return self.codec == "alac"

    @property
    def ext(self) -> str:
        return "opus" if self.codec == "opus" else "m4a"

    @property
    def label(self) -> str:
        return {"opus": "Opus", "aac": "AAC", "alac": "ALAC"}[self.codec]


class FlacLiteConfig(DestinationConfig):
    """Fourth destination (DESIGN 14.8): FLAC with a sample rate and bit depth ceiling.

    Files already within the limits are written like the FLAC destination (tags rewritten, audio
    frames identical). Others are re-encoded: 88.2/176.4 kHz -> 44.1, 96/192 -> 48, more than
    16 bit -> 16 bit with triangular dither. Each limit can be switched off on its own.
    """

    enabled: bool = False
    limit_rate: bool = True  # cap the sample rate at 44.1 / 48 kHz (by family)
    limit_depth: bool = True  # cap the bit depth at 16 (dither)
    compression: int = Field(LITE_DEFAULT_COMPRESSION, ge=0, le=LITE_MAX_COMPRESSION)
    fill_md5: bool = True  # passthrough files with a zero MD5: as in the FLAC destination
    checksums: Literal["none", "ffp", "md5", "both"] = "none"  # DESIGN 17.9


def _is_alac(path: str) -> bool:
    """Best effort: an existing M4A whose codec is ALAC (history and reports only know the path)."""
    try:
        from mutagen.mp4 import MP4

        return str(MP4(path).info.codec).lower().startswith("alac")
    except Exception:  # noqa: BLE001 - a missing or unreadable file is shown as AAC
        return False


def dest_label(destination: str, cfg: DestinationConfig | None = None, path: str | None = None) -> Any:
    """Human label of a destination: FLAC / MP3, and for the third one Opus or AAC (from the
    profile's codec, or - history, reports - from the extension of the file)."""
    if destination == "flac":
        return "FLAC"
    if destination == "mp3":
        return "MP3"
    if destination == "flac_lite":
        return Msg("dest.flac_lite")
    # the third destination is the phone, the codec only a suffix: "Telefono (ALAC)"
    if isinstance(cfg, OpusConfig):
        return Msg("dest.phone", codec=cfg.label)
    if path:
        low = path.lower()
        if low.endswith((".m4a", ".mp4", ".aac")):
            return Msg("dest.phone", codec="ALAC" if _is_alac(path) else "AAC")
        if low.endswith((".opus", ".ogg")):
            return Msg("dest.phone", codec="Opus")
    return Msg("dest.phone_any")


def load_configs(p: ExportProfile) -> dict[str, DestinationConfig]:
    return {
        "flac": FlacConfig(**p.flac),
        "mp3": Mp3Config(**p.mp3),
        "opus": OpusConfig(**(p.opus or {})),
        "flac_lite": FlacLiteConfig(**(p.flac_lite or {})),
    }


class ExportProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    flac: FlacConfig = Field(default_factory=FlacConfig)
    mp3: Mp3Config = Field(default_factory=Mp3Config)
    opus: OpusConfig = Field(default_factory=OpusConfig)
    flac_lite: FlacLiteConfig = Field(default_factory=FlacLiteConfig)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise LocalizedValueError(Msg("profile.name_empty"))
        return v


def encoder_view(p: EncoderProfile) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "mode": p.mode,
        "vbr_quality": p.vbr_quality,
        "min_bitrate": p.min_bitrate,
        "max_bitrate": p.max_bitrate,
        "bitrate": p.bitrate,
        "crc": p.crc,
        "id3_version": p.id3_version,
        "id3v1": p.id3v1,
    }


def export_profile_view(p: ExportProfile, settings: Settings | None = None) -> dict[str, Any]:
    flac = FlacConfig(**p.flac).model_dump()
    mp3 = Mp3Config(**p.mp3).model_dump()
    opus = OpusConfig(**(p.opus or {})).model_dump()
    lite = FlacLiteConfig(**(p.flac_lite or {})).model_dump()
    if settings is not None:  # an empty base path means the destination default
        flac["base_path"] = flac["base_path"] or str(settings.default_base("flac"))
        mp3["base_path"] = mp3["base_path"] or str(settings.default_base("mp3"))
        phone_base = settings.default_base_opt("opus")
        opus["base_path"] = opus["base_path"] or (str(phone_base) if phone_base else "")
        lite_base = settings.default_base_opt("flac_lite")
        lite["base_path"] = lite["base_path"] or (str(lite_base) if lite_base else "")
    return {"id": p.id, "name": p.name, "position": p.position, "flac": flac, "mp3": mp3, "opus": opus,
            "flac_lite": lite}


def lame_args(p: EncoderProfile | EncoderProfileIn) -> list[str]:
    """``lame`` arguments for the profile (input/output and quiet flags excluded)."""
    if p.mode == "vbr":
        args = ["-V", str(p.vbr_quality), "-b", str(p.min_bitrate), "-B", str(p.max_bitrate)]
    elif p.mode == "cbr":
        args = ["--cbr", "-b", str(p.bitrate)]
    else:
        args = ["--abr", str(p.bitrate)]
    if p.crc:
        args.append("-p")
    return args


# ------------------------------------------------------------------ seed


def seed_export(engine: Engine, settings: Settings | None = None) -> None:
    with Session(engine) as s:
        if s.exec(select(EncoderProfile)).first() is None:
            s.add(EncoderProfile(name="V0 (default)", mode="vbr", vbr_quality=0,
                                 min_bitrate=64, max_bitrate=320, crc=False,
                                 id3_version="2.4", id3v1=False))
            s.add(EncoderProfile(name="CBR 320", mode="cbr", bitrate=320, crc=False,
                                 id3_version="2.4", id3v1=False))
            s.commit()
        if s.exec(select(ExportProfile)).first() is None:
            default_enc = s.exec(select(EncoderProfile).order_by("id")).first()  # type: ignore[arg-type]
            s.add(
                ExportProfile(
                    name="Standard",
                    flac=FlacConfig(
                        cover_mode="source", base_path=str(settings.default_base("flac")) if settings else ""
                    ).model_dump(),
                    mp3=Mp3Config(
                        cover_mode="source",
                        base_path=str(settings.default_base("mp3")) if settings else "",
                        encoder_profile_id=default_enc.id if default_enc else None,
                    ).model_dump(),
                    opus=OpusConfig(
                        base_path=str(settings.default_base_opt("opus") or "") if settings else ""
                    ).model_dump(),
                    flac_lite=FlacLiteConfig(
                        base_path=str(settings.default_base_opt("flac_lite") or "") if settings else ""
                    ).model_dump(),
                )
            )
            s.commit()
        if settings is not None:  # profiles written before base paths existed (or without one)
            for row in s.exec(select(ExportProfile)).all():
                changed = False
                for d in DESTINATIONS:
                    cfg = dict(getattr(row, d) or {})
                    if not cfg.get("base_path"):
                        default = settings.default_base_opt(d)
                        if default is not None:
                            cfg["base_path"] = str(default)
                            setattr(row, d, cfg)
                            changed = True
                if changed:
                    s.add(row)
            s.commit()


# ------------------------------------------------------------------ global settings


def get_setting(session: Session, key: str, default: Any = None) -> Any:
    row = session.get(AppSetting, key)
    return default if row is None or row.value is None else row.value


def set_setting(session: Session, key: str, value: Any) -> None:
    store_setting(session, key, value)
    session.commit()


def store_setting(session: Session, key: str, value: Any) -> None:
    row = session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key)
    row.value = value
    session.add(row)


def get_intl_format(session: Session) -> str:
    """The international-titles format (DESIGN 18.10); the default when nothing valid is stored."""
    try:
        return validate_intl_format(get_setting(session, SETTING_INTL_FORMAT))
    except LocalizedValueError:
        return DEFAULT_INTL_FORMAT


def get_replacements(session: Session) -> dict[str, str]:
    val = get_setting(session, SETTING_REPLACEMENTS)
    return dict(val) if isinstance(val, dict) else dict(DEFAULT_REPLACEMENTS)


def dots_only(session: Session) -> str:
    value = get_setting(session, "dots_only")
    return value if isinstance(value, str) else SanitizeConfig().dots_only


def sanitize_config(session: Session) -> SanitizeConfig:
    return SanitizeConfig(replacements=get_replacements(session), dots_only=dots_only(session), **path_options(session))


def path_options(session: Session) -> dict[str, bool]:
    return {key: get_setting(session, key) is not False for key in PATH_OPTIONS}


def validate_replacements(table: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in table.items():
        if len(k) != 1:
            raise LocalizedValueError(Msg("profile.key_single", key=k))
        if not isinstance(v, str):
            raise LocalizedValueError(Msg("profile.values_text"))
        if any(c in v for c in ("/", "\\", "\x00")):
            raise LocalizedValueError(Msg("profile.value_slash", key=k))
        out[k] = v
    for ch in '/\\:*?"<>|':
        if ch not in out:  # the illegal ones must always be handled
            out[ch] = DEFAULT_REPLACEMENTS.get(ch, "")
    return out


