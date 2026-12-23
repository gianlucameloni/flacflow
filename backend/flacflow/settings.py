"""Application settings read from the environment."""

import os
import re
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .i18n import LocalizedValueError, Msg

REPO_ROOT = Path(__file__).resolve().parents[2]

# Conventional container mount points (DESIGN 12.8): when the matching variable is empty, a volume mounted
# here is used as the root; a folder that is not a mount point (the image's own, or nothing) is not.
CONVENTION_ARCHIVE = Path("/archive")
CONVENTION_REFERENCE = Path("/reference")
CONVENTION_EXPORT = Path("/export")


def _unescape_mountinfo(field: str) -> str:
    """``/proc/self/mountinfo`` writes space, tab, newline and backslash as octal escapes."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


@lru_cache
def mount_points() -> frozenset[str]:
    """The mount points of this process (Linux: ``/proc/self/mountinfo``, which also sees a bind mount of a
    folder of the same filesystem; elsewhere empty, the caller falls back to ``os.path.ismount``)."""
    try:
        text = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return frozenset()
    out: set[str] = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) > 4:
            out.add(os.path.normpath(_unescape_mountinfo(parts[4])))
    return frozenset(out)


def is_mounted(path: Path) -> bool:
    """A volume is mounted exactly at ``path``."""
    norm = os.path.normpath(str(path))
    mounts = mount_points()
    return norm in mounts if mounts else os.path.ismount(norm)

DEV_DIR = REPO_ROOT / "dev"

# lyrics service (DESIGN 18.1); tests point FLACFLOW_LRCLIB_URL at a local stub
LRCLIB_URL = "https://lrclib.net"

# Matches "CD1", "CD 2", "Disc 2", "Disk 02", "Disc 1 - Title", ... (case-insensitive).
# The named group "disc" captures the disc number.
DEFAULT_DISC_REGEX = r"^(?:cd|dis[ck])\s*[._-]?\s*(?P<disc>\d+)(?:\W.*)?$"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")

    # release version, injected at image build time (semantic-release); "dev" when run from source
    version: str = Field("0.0.0-dev", validation_alias=AliasChoices("FLACFLOW_VERSION", "version"))
    build_commit: str = Field("", validation_alias="FLACFLOW_COMMIT")
    build_date: str = Field("", validation_alias="FLACFLOW_BUILD_DATE")
    source: Path = Field(
        DEV_DIR / "source", validation_alias=AliasChoices("FLACFLOW_SOURCE", "source")
    )
    export_flac: Path = Field(
        DEV_DIR / "export" / "flac",
        validation_alias=AliasChoices("FLACFLOW_EXPORT_FLAC", "export_flac"),
    )
    export_mp3: Path = Field(
        DEV_DIR / "export" / "mp3",
        validation_alias=AliasChoices("FLACFLOW_EXPORT_MP3", "export_mp3"),
    )
    # allowed export roots (DESIGN 12.6): comma-separated container paths; empty = the two legacy
    # variables above
    export_roots: str = Field(
        "", validation_alias=AliasChoices("FLACFLOW_EXPORT_ROOTS", "export_roots")
    )
    # allowed archive roots (DESIGN 12.7): comma-separated container paths; empty = no archive
    archive_roots: str = Field(
        "", validation_alias=AliasChoices("FLACFLOW_ARCHIVE_ROOTS", "archive_roots")
    )
    # read-only reference roots (DESIGN 14.13): ':' (or ',') separated container paths; empty = none
    reference_roots: str = Field(
        "", validation_alias=AliasChoices("FLACFLOW_REFERENCE_ROOTS", "reference_roots")
    )
    config: Path = Field(
        DEV_DIR / "config", validation_alias=AliasChoices("FLACFLOW_CONFIG", "config")
    )
    # ZIP import (DESIGN 13.2): where archives are extracted (default: <config>/staging) and limits
    staging: Path | None = Field(
        None, validation_alias=AliasChoices("FLACFLOW_STAGING", "staging")
    )
    zip_max_entries: int = Field(
        20000, validation_alias=AliasChoices("FLACFLOW_ZIP_MAX_ENTRIES", "zip_max_entries")
    )
    zip_max_bytes: int = Field(  # total uncompressed size of the members
        50 * 1024**3, validation_alias=AliasChoices("FLACFLOW_ZIP_MAX_BYTES", "zip_max_bytes")
    )
    zip_max_ratio: int = Field(  # compression-ratio bomb guard (uncompressed / compressed)
        200, validation_alias=AliasChoices("FLACFLOW_ZIP_MAX_RATIO", "zip_max_ratio")
    )
    zip_free_margin: int = Field(  # free space to leave after the extraction
        512 * 1024**2,
        validation_alias=AliasChoices("FLACFLOW_ZIP_FREE_MARGIN", "zip_free_margin"),
    )
    max_encoders: int = Field(2, validation_alias=AliasChoices("MAX_ENCODERS", "max_encoders"))
    max_integrity_workers: int = Field(
        2, ge=1, validation_alias=AliasChoices("MAX_INTEGRITY_WORKERS", "max_integrity_workers")
    )

    @property
    def integrity_workers(self) -> int:
        return max(1, min(self.max_encoders, self.max_integrity_workers))

    root_path: str = Field("", validation_alias=AliasChoices("ROOT_PATH", "root_path"))
    # comma-separated Host header allow-list (DNS-rebinding protection); "*" = no check
    allowed_hosts: str = Field(
        "*", validation_alias=AliasChoices("FLACFLOW_ALLOWED_HOSTS", "allowed_hosts")
    )
    static_dir: Path | None = Field(
        None, validation_alias=AliasChoices("FLACFLOW_STATIC", "static_dir")
    )
    lrclib_url: str = Field(
        LRCLIB_URL, validation_alias=AliasChoices("FLACFLOW_LRCLIB_URL", "lrclib_url")
    )
    disc_regex: str = Field(
        DEFAULT_DISC_REGEX, validation_alias=AliasChoices("FLACFLOW_DISC_REGEX", "disc_regex")
    )

    @property
    def allowed_host_list(self) -> list[str]:
        hosts = [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]
        return hosts or ["*"]

    @property
    def allowed_roots(self) -> list[Path]:
        """Absolute, normalized export roots (duplicates removed, order kept)."""
        raw = [r.strip() for r in self.export_roots.split(",") if r.strip()]
        if raw:
            paths = [Path(r) for r in raw]
        elif is_mounted(CONVENTION_EXPORT):
            paths = [CONVENTION_EXPORT]  # one volume on /export: the profiles pick their base folders inside it
        else:
            paths = [self.export_flac, self.export_mp3]
        out: list[Path] = []
        for p in paths:
            q = Path(os.path.normpath(p.absolute()))
            if q not in out:
                out.append(q)
        return out

    @property
    def archive_root_paths(self) -> list[Path]:
        """Absolute, normalized archive roots (duplicates removed, order kept): ``FLACFLOW_ARCHIVE_ROOTS``, else a
        volume mounted on ``/archive``, else none."""
        out: list[Path] = []
        configured = self.archive_roots.strip()
        if not configured and is_mounted(CONVENTION_ARCHIVE):
            configured = str(CONVENTION_ARCHIVE)
        for r in configured.split(","):
            if not r.strip():
                continue
            q = Path(os.path.normpath(Path(r.strip()).absolute()))
            if q not in out:
                out.append(q)
        return out

    @property
    def reference_root_paths(self) -> list[Path]:
        """Configured reference roots, absolute and normalized (duplicates removed); not yet
        validated: see ``destinations.effective_reference_roots``. ``FLACFLOW_REFERENCE_ROOTS``, else a volume
        mounted on ``/reference``, else none."""
        out: list[Path] = []
        configured = self.reference_roots.strip()
        if not configured and is_mounted(CONVENTION_REFERENCE):
            configured = str(CONVENTION_REFERENCE)
        for r in configured.replace(",", os.pathsep).split(os.pathsep):
            if not r.strip():
                continue
            q = Path(os.path.normpath(Path(r.strip()).absolute()))
            if q not in out:
                out.append(q)
        return out

    def roots_for(self, kind: str) -> list[Path]:
        if kind == "reference":
            return self.reference_root_paths
        return self.archive_root_paths if kind == "archive" else self.allowed_roots

    def _sibling_default_base(self, name: str) -> Path | None:
        """A ``name`` folder inside an export root that neither contains nor sits inside the
        default FLAC / MP3 folders, so the copies never end up in another destination's library.
        ``None`` when the roots leave no such place."""
        others = [self.default_base("flac"), self.default_base("mp3")]
        roots = self.allowed_roots
        cands = [Path(os.path.normpath(self.export_flac.absolute())).parent / name]
        cands += [r / name for r in roots]
        for c in cands:
            if not any(c == r or c.is_relative_to(r) for r in roots):
                continue
            if any(c == o or c.is_relative_to(o) or o.is_relative_to(c) for o in others):
                continue
            return c
        return None

    def lite_default_base(self) -> Path | None:
        """Default base of FLAC ridotto (DESIGN 14.8): a ``flac_lite`` sibling folder."""
        return self._sibling_default_base("flac_lite")

    def phone_default_base(self) -> Path | None:
        """Suggest a separate ``phone`` sibling directory when the export paths allow it."""
        return self._sibling_default_base("phone")

    def default_base_opt(self, destination: str) -> Path | None:
        if destination == "flac_lite":
            return self.lite_default_base()
        return self.phone_default_base() if destination == "opus" else self.default_base(destination)

    def default_base(self, destination: str) -> Path:
        """Base path of a destination when a profile has none: the legacy variable, or - when
        ``FLACFLOW_EXPORT_ROOTS`` does not cover it - a ``flac``/``mp3`` folder in the first root.
        The phone and reduced-FLAC destinations have a sibling folder, or none (the user chooses)."""
        if destination in ("opus", "flac_lite"):
            base = self.default_base_opt(destination)
            if base is None:
                raise LocalizedValueError(Msg("dest.lite_no_default" if destination == "flac_lite" else "dest.phone_no_default"))
            return base
        p = self.export_flac if destination == "flac" else self.export_mp3
        p = Path(os.path.normpath(p.absolute()))
        roots = self.allowed_roots
        if any(p == r or p.is_relative_to(r) for r in roots):
            return p
        return roots[0] / destination

    @property
    def db_path(self) -> Path:
        return self.config / "flacflow.db"

    @property
    def staging_dir(self) -> Path:
        return Path(os.path.normpath((self.staging or self.config / "staging").absolute()))

    @property
    def pictures_dir(self) -> Path:
        return self.config / "pictures"

    @property
    def thumbs_dir(self) -> Path:
        return self.config / "thumbs"

    @property
    def spectrograms_dir(self) -> Path:
        return self.config / "cache" / "spectrograms"

    def ensure_dirs(self) -> None:
        for p in (self.config, self.pictures_dir, self.thumbs_dir, self.spectrograms_dir):
            p.mkdir(parents=True, exist_ok=True)
        # DESIGN 17.10: scripts the administrator drops in ``hooks`` run after an export; ``tmp``
        # holds the result file handed to them (removed when the script ends)
        for name in ("hooks", "tmp"):
            (self.config / name).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


class LocalSettings(Settings):
    """The local launcher supplies native paths independently of container mounts and settings."""

    # Keep removable media tied to the directory present at launch, even if its path is reused.
    extra_export: tuple[Path, int, int] | None = None
    local_roots: dict[str, tuple[Path, int, int]] = Field(default_factory=dict)

    def _active_roots(self, kind: str) -> list[Path]:
        if entry := self.local_roots.get(kind):
            folder, device, inode = entry
            try:
                stat = folder.lstat()
                if (stat.st_dev, stat.st_ino) == (device, inode):
                    return [folder]
            except OSError:
                pass
        return []

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings,
                                   dotenv_settings, file_secret_settings):
        return (init_settings,)

    @property
    def allowed_roots(self) -> list[Path]:
        roots = [self.export_flac.parent]
        if self.extra_export:
            folder, device, inode = self.extra_export
            try:
                stat = folder.lstat()
            except OSError:
                return roots
            if (stat.st_dev, stat.st_ino) == (device, inode):
                roots.append(folder)
        return roots

    @property
    def archive_root_paths(self) -> list[Path]:
        return self._active_roots("archive")

    @property
    def reference_root_paths(self) -> list[Path]:
        return self._active_roots("reference")
