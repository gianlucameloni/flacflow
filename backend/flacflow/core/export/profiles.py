"""Encoder/export profiles: validation, seeding and global export settings."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import Engine
from sqlmodel import Session, select

from ...db.models import AppSetting, EncoderProfile, ExportProfile
from ...settings import Settings
from ..template import DEFAULT_REPLACEMENTS, SanitizeConfig

COVER_PRESETS = (500, 600, 800, 1000, 1200, 1400, 1600, 3000)
LAME_BITRATES = (8, 16, 24, 32, 40, 48, 64, 80, 96, 112, 128, 144, 160, 192, 224, 256, 320)
DEFAULT_TEMPLATE = (
    "{albumartist|artist}/{year?[{year}] }{album}/{multidisc?Disc {disc}/}{track:02}. {title}"
)

SETTING_REPLACEMENTS = "sanitize_replacements"

# file types that can travel with a FLAC album (DESIGN 13.7); "jpg" also stands for ".jpeg"
EXTRA_EXTENSIONS = ("pdf", "cue", "log", "txt", "jpg", "png")
DEFAULT_EXTRA_EXTENSIONS = ["pdf"]
MANIFEST_NAME = "flacflow.json"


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
            raise ValueError("nome vuoto")
        return v

    @model_validator(mode="after")
    def _check(self) -> EncoderProfileIn:
        if self.mode == "vbr":
            for label, v in (("minimo", self.min_bitrate), ("massimo", self.max_bitrate)):
                if v not in LAME_BITRATES:
                    raise ValueError(f"bitrate {label} non valido: {v}")
            if self.min_bitrate > self.max_bitrate:
                raise ValueError("il bitrate minimo supera il massimo")
        elif self.mode == "cbr":
            if self.bitrate not in LAME_BITRATES:
                raise ValueError(f"bitrate CBR non valido: {self.bitrate}")
        elif not 8 <= self.bitrate <= 320:
            raise ValueError("bitrate ABR fuori intervallo (8-320)")
        return self


class DestinationConfig(BaseModel):
    enabled: bool = True
    # absolute container path inside an allowed export root (DESIGN 12.6); "" = the default
    base_path: str = ""
    template: str = DEFAULT_TEMPLATE
    cover_mode: Literal["source", "max"] = "source"
    cover_max_px: int = 1000
    jpeg_quality: int = Field(90, ge=1, le=100)
    cover_jpg: bool = False
    replaygain: Literal["off", "track", "album"] = "off"  # DESIGN 12.3 ("album" = track + album)
    verify: bool = True  # re-read and check every file after writing it (DESIGN 12.4-A)

    @field_validator("base_path")
    @classmethod
    def _base(cls, v: str) -> str:
        v = v.strip()
        if "\x00" in v:
            raise ValueError("cartella base non valida")
        return v if v in ("", "/") else v.rstrip("/")

    @field_validator("template")
    @classmethod
    def _tpl(cls, v: str) -> str:
        from ..template import validate

        if not v.strip():
            raise ValueError("template vuoto")
        err = validate(v)
        if err is not None:
            raise ValueError(f"template non valido: {err}")
        return v

    @field_validator("cover_max_px")
    @classmethod
    def _px(cls, v: int) -> int:
        if not 100 <= v <= 10000:
            raise ValueError("dimensione copertina fuori intervallo (100-10000)")
        return v


class FlacConfig(DestinationConfig):
    """FLAC destination: the common options plus extra files (13.7) and the manifest (13.8)."""

    extra_files: bool = True
    extra_exts: list[str] = Field(default_factory=lambda: list(DEFAULT_EXTRA_EXTENSIONS))
    manifest: bool = False

    @field_validator("extra_exts")
    @classmethod
    def _exts(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for e in v:
            e = str(e).strip().lower().lstrip(".")
            if e == "jpeg":
                e = "jpg"
            if e not in EXTRA_EXTENSIONS:
                raise ValueError(f"estensione non consentita: «{e}»")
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


class ExportProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    flac: FlacConfig = Field(default_factory=FlacConfig)
    mp3: Mp3Config = Field(default_factory=Mp3Config)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("nome vuoto")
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
    if settings is not None:  # an empty base path means the destination default
        flac["base_path"] = flac["base_path"] or str(settings.default_base("flac"))
        mp3["base_path"] = mp3["base_path"] or str(settings.default_base("mp3"))
    return {"id": p.id, "name": p.name, "position": p.position, "flac": flac, "mp3": mp3}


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
                )
            )
            s.commit()
        if settings is not None:  # profiles written before base paths existed (or without one)
            for row in s.exec(select(ExportProfile)).all():
                changed = False
                for d in ("flac", "mp3"):
                    cfg = dict(getattr(row, d))
                    if not cfg.get("base_path"):
                        cfg["base_path"] = str(settings.default_base(d))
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
    row = session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key)
    row.value = value
    session.add(row)
    session.commit()


def get_replacements(session: Session) -> dict[str, str]:
    val = get_setting(session, SETTING_REPLACEMENTS)
    return dict(val) if isinstance(val, dict) else dict(DEFAULT_REPLACEMENTS)


def sanitize_config(session: Session) -> SanitizeConfig:
    return SanitizeConfig(replacements=get_replacements(session))


def validate_replacements(table: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in table.items():
        if len(k) != 1:
            raise ValueError(f"la chiave «{k}» deve essere un solo carattere")
        if not isinstance(v, str):
            raise ValueError("i valori devono essere testo")
        if any(c in v for c in ("/", "\\", "\x00")):
            raise ValueError(f"il valore per «{k}» non può contenere / \\")
        out[k] = v
    for ch in '/\\:*?"<>|':
        if ch not in out:  # the illegal ones must always be handled
            out[ch] = DEFAULT_REPLACEMENTS.get(ch, "")
    return out


