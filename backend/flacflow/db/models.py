"""SQLModel tables.

Tags are stored as JSON ``{key: [values...]}``; pictures as JSON lists of refs
``{"hash", "type", "description"}`` pointing into the ``picture`` table / blob store.
Each track has both an ``original_*`` snapshot (immutable) and ``current_*`` state (overlay).
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Column, Index
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class Workspace(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    root_rel: str  # relative to FLACFLOW_SOURCE ('' = the source root itself)
    name: str
    status: str = "loading"  # loading | loaded | error
    error: str | None = None
    warnings: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow)
    loaded_at: datetime | None = None
    track_count: int = 0
    album_count: int = 0
    # seq of the last *applied* changeset (0 = nothing applied): linear undo/redo pointer
    undo_cursor: int = 0


class Album(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(foreign_key="workspace.id", index=True)
    folder_rel: str  # relative to FLACFLOW_SOURCE
    position: int = 0
    cover_file: str | None = None  # folder image (cover.jpg...) relative to FLACFLOW_SOURCE
    provider_id: int | None = Field(default=None, foreign_key="provider.id")


class Picture(SQLModel, table=True):
    hash: str = Field(primary_key=True)  # sha256 of the bytes; blob at pictures/<hash>.<ext>
    mime: str
    ext: str
    width: int = 0
    height: int = 0
    size: int = 0


class Track(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(foreign_key="workspace.id", index=True)
    album_id: int = Field(foreign_key="album.id", index=True)
    position: int = 0
    rel_path: str  # relative to FLACFLOW_SOURCE
    size: int
    mtime_ns: int
    disc_folder: str | None = None  # name of the disc-like parent folder, if any
    suggested_disc: int | None = None  # proposed DISCNUMBER from the folder name
    sample_rate: int = 0
    bit_depth: int = 0
    channels: int = 0
    duration: float = 0.0
    original_tags: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    current_tags: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    original_pictures: list[Any] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    current_pictures: list[Any] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )


class Changeset(SQLModel, table=True):
    __table_args__ = (Index("ix_changeset_ws_seq", "workspace_id", "seq", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    workspace_id: int = Field(foreign_key="workspace.id", index=True)
    seq: int  # 1-based position in the linear history
    label: str
    kind: str = "edit"  # edit | restore | rule | ... (future phases)
    created_at: datetime = Field(default_factory=utcnow)


class Change(SQLModel, table=True):
    """Per-track before/after. ``before``/``after`` hold the changed facets only:
    ``{"tags": {...}}`` and/or ``{"pictures": [...]}``."""

    id: int | None = Field(default=None, primary_key=True)
    changeset_id: int = Field(foreign_key="changeset.id", index=True)
    track_id: int = Field(foreign_key="track.id", index=True)
    before: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    after: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))


class Provider(SQLModel, table=True):
    """A store/source (OTOTOY, Bandcamp...) owning an ordered pipeline of rules."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    use_common: bool = True
    # optional suggestion hints: {"path_regex": "", "tag_key": "", "tag_regex": ""}
    hints: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    position: int = 0


class Rule(SQLModel, table=True):
    """A pipeline step. ``provider_id`` NULL + ``pipeline == 'common'`` = the Common pipeline."""

    id: int | None = Field(default=None, primary_key=True)
    provider_id: int | None = Field(default=None, foreign_key="provider.id", index=True)
    pipeline: str = "provider"  # provider | common
    position: int = 0
    type: str
    params: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    enabled: bool = True
