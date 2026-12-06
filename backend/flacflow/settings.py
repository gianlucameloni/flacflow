"""Application settings, read from the environment (see docs/PLAN.md)."""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEV_DIR = REPO_ROOT / "dev"

# Matches "CD1", "CD 2", "Disc 2", "Disk 02", "Disc 1 - Title", ... (case-insensitive).
# The named group "disc" captures the disc number.
DEFAULT_DISC_REGEX = r"^(?:cd|dis[ck])\s*[._-]?\s*(?P<disc>\d+)(?:\W.*)?$"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(populate_by_name=True, extra="ignore")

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
    config: Path = Field(
        DEV_DIR / "config", validation_alias=AliasChoices("FLACFLOW_CONFIG", "config")
    )
    max_encoders: int = Field(2, validation_alias=AliasChoices("MAX_ENCODERS", "max_encoders"))
    root_path: str = Field("", validation_alias=AliasChoices("ROOT_PATH", "root_path"))
    # comma-separated Host header allow-list (DNS-rebinding protection); "*" = no check
    allowed_hosts: str = Field(
        "*", validation_alias=AliasChoices("FLACFLOW_ALLOWED_HOSTS", "allowed_hosts")
    )
    static_dir: Path | None = Field(
        None, validation_alias=AliasChoices("FLACFLOW_STATIC", "static_dir")
    )
    disc_regex: str = Field(
        DEFAULT_DISC_REGEX, validation_alias=AliasChoices("FLACFLOW_DISC_REGEX", "disc_regex")
    )

    @property
    def allowed_host_list(self) -> list[str]:
        hosts = [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]
        return hosts or ["*"]

    @property
    def db_path(self) -> Path:
        return self.config / "flacflow.db"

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
